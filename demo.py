"""Run an offline backtest on the bundled synthetic observations."""
import json
from pathlib import Path
from business_sensors import Event, backtest
from examples.retention import retention

data = Path(__file__).parent / "examples"
events = [Event(**json.loads(row)) for row in (data/"events.jsonl").read_text().splitlines()]
population = {(r["tenant"],r["entity"]):r["positive"]
              for r in json.loads((data/"population.json").read_text())}
report = backtest(retention, events, population=population,
                  records=json.loads((data/"answers.json").read_text()))
for row in report["trace"]:
    print(row["at"], row["entity"], row["status"], row.get("summary",""))
print("Recorded assessments requested:",report["requests"])
print(json.dumps(report["coverage"],indent=2))
