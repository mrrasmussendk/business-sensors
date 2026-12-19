import json
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from business_sensors import ChatModel, Event, Finding, Runtime, Unavailable, backtest, sensor
from business_sensors.__main__ import stream
from examples.retention import retention, adoption

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT/'examples'
EVENTS = list(stream((DEMO/'events.jsonl').read_text().splitlines()))
RECORDS = json.loads((DEMO/'answers.json').read_text())
LABELS = {('demo',x):x in 'AD' for x in 'ABCD'}


def event(i, severity=1, tenant='a'):
    return Event(str(i),'tick',tenant,'X',i,i,{'severity':severity})


@sensor("warning","tick",cooldown=10)
def warning(e,c):
    return Finding("warning",e.data['severity'],"Look here")


class Tests(unittest.TestCase):
    def test_population_includes_silent_accounts(self):
        r=backtest(retention, reversed(EVENTS), records=RECORDS, population=LABELS)
        self.assertEqual(r['coverage']['recall'],.5)
        self.assertEqual(r['coverage']['missed_without_trigger'],1)
        self.assertEqual(r['counts'],dict(quiet=2,suppressed=1,open=1,escalate=1))
        self.assertEqual(r['requests'],4)

    def test_missing_judgments_do_not_become_success(self):
        r=backtest(retention,EVENTS,population=LABELS)
        self.assertIsNone(r['coverage']['precision'])
        self.assertIsNone(r['coverage']['recall'])
        self.assertFalse(r['findings'])

    def test_model_change(self):
        r=backtest(retention,EVENTS,records=RECORDS,model_id="changed")
        self.assertEqual(r['counts']['unknown'],4)

    def test_late_context(self):
        observed=[]
        def fake(question, evidence):
            observed.append(evidence['notes'])
            return {'risk':'high'}
        with Runtime([retention],model=fake) as h:
            for e in EVENTS:
                h.ingest(e)
        self.assertEqual(len(observed),4)
        self.assertEqual(observed[2],observed[0])
        self.assertIn("cancel",observed[3][0])

    def test_tenant_history(self):
        with Runtime([retention],model=lambda *_:self.fail("Unexpected call")) as h:
            h.ingest(EVENTS[0])
            self.assertEqual(h.ingest(replace(EVENTS[2],tenant="other"))[0]['status'],'unknown')

    def test_two_subscribers(self):
        with Runtime([retention,adoption]) as h:
            out=h.ingest(replace(EVENTS[2],data={'drop_percent':100}))
            self.assertEqual([x['status'] for x in out],['unknown','open'])

    def test_cooldown_and_severity(self):
        rows=[event(1),event(2),event(3,2),event(12,2),event(13,2)]
        self.assertEqual([x['status'] for x in backtest(warning,rows)['trace']],
                         ['open','suppressed','escalate','suppressed','remind'])

    def test_id_collision(self):
        with Runtime([warning]) as h:
            h.ingest(event(1))
            self.assertEqual(h.ingest(event(1)),[])
            with self.assertRaises(ValueError):
                h.ingest(event(1,2))
            self.assertEqual(h.ingest(event(1,tenant='b'))[0]['status'],'open')

    def test_reject_out_of_order_availability(self):
        with Runtime([warning]) as h:
            h.ingest(event(4))
            with self.assertRaises(ValueError):
                h.ingest(event(1))

    def test_restart_and_outbox(self):
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/'state.db'
            with Runtime([warning],db) as h:
                original=h.ingest(event(1))
            with Runtime([warning],db) as h:
                self.assertEqual(h.pending(),original)
                self.assertEqual(h.ingest(event(1)),[])
                self.assertEqual(h.ingest(event(2))[0]['status'],'suppressed')
                h.acknowledge(original[0]['finding_id'])
            with Runtime([warning],db) as h:
                self.assertFalse(h.pending())

    def test_memory(self):
        @sensor("count","tick")
        def counter(e,c):
            c.memory['n']=c.memory.get('n',0)+1
            if c.memory['n']==2:
                return Finding("repeat",1,"Twice")
        r=backtest(counter,[event(1),event(2,tenant='b'),event(3)])
        self.assertEqual([x['at'] for x in r['findings']],[3])

    def test_daily_budget(self):
        @sensor("quota","tick",daily_calls=1)
        def limited(e,c):
            c.investigate("Rate this",{})
        with Runtime([limited],model=lambda *_:{}) as h:
            results=[h.ingest(e)[0]['status'] for e in (event(1),event(2),event(2,tenant='b'),event(86400))]
            self.assertEqual(results,['quiet','unknown','quiet','quiet'])

    def test_rollback(self):
        @sensor("broken","tick")
        def broken(e,c):
            raise RuntimeError("fail")
        with Runtime([warning,broken]) as h:
            with self.assertRaises(RuntimeError):
                h.ingest(event(1))
            self.assertFalse(h.pending())
            self.assertEqual(h.db.execute('select count(*) from events').fetchone()[0],0)

    @patch('business_sensors.model.request.build_opener')
    def test_adapter(self,opener):
        client=ChatModel('http://127.0.0.1:8080/v1/chat/completions','demo')
        body={'choices':[{'message':{'content':json.dumps({'risk':'high'})}}]}
        opener.return_value.open.return_value=BytesIO(json.dumps(body).encode())
        self.assertEqual(client("Classify",{})['risk'],'high')
        opener.return_value.open.return_value=BytesIO(b'not JSON')
        with self.assertRaises(Unavailable):
            client("Classify",{})

    def test_cli_no_live_replay(self):
        p=subprocess.run([sys.executable,'-m','business_sensors','replay',
                          'examples.retention:retention','--live'],capture_output=True,cwd=ROOT)
        self.assertEqual(p.returncode,2)
        self.assertIn(b'offline',p.stderr)


if __name__=="__main__":
    unittest.main()
