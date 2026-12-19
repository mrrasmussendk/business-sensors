# How do we know more people are using the PDF service?

An invoice might show 10,000 PDFs. One overnight job could have made every
one of them. To count people, look for a successful action tied to an
authenticated person in the application where they work.

Suppose a lending officer clicks **Generate offer**. The lending portal knows
who clicked, which workflow they used and whether the PDF was produced.
The PDF provider may see only the bank's shared API key. In that case the
portal is the place to collect evidence.

## Try it in two minutes

From the repository root with Python 3.10+ in a virtual environment:

```sh
python -m pip install '.[yaml]'
python -m examples.pdf_usage
```

Open [the twelve sample requests](examples/connectors/pdf.csv). The example
compares two complete Monday-to-Monday windows in UTC, March 30–April 5
and April 6–12, 2026, for one bank, agreement and mortgage workflow.

| Week | Successful human requests | Different people | What happened |
| --- | ---: | ---: | --- |
| First | 3 | 2 | u1 made two requests and u2 made one. |
| Second | 6 | 5 | u1 made two requests and u2 through u5 each made one. |

A failure, a scheduled service account and a request from another workflow
are excluded. The comparison emits only a summary. No actor keys enter the
sensor runtime, broker or model in this example.

```json
{"workflow":"mortgage-offers","previous_users":2,"current_users":5,"net_new":3}
```

Here net_new means the difference in weekly active counts. It cannot tell
you how many first-time users joined. The [example rule](examples/connectors/growth.yaml)
asks for a review when at least five people used the feature this week
and the count grew by at least three. These numbers are illustrative internal
settings. The calculation uses no LLM.

## Where to get the data when purchasing software

| How people use the service | What to connect | What you can measure |
| --- | --- | --- |
| Staff work directly in a supplier web app | Supplier audit export with successful generation events and stable user keys | Distinct active accounts. Confirm whether accounts map to individual people. |
| Your portal calls the supplier with one API key | Portal audit trail after the supplier confirms success | Distinct initiating users by workflow, even when the vendor sees one client. |
| A background service generates documents | Job results and business transaction records | Completed jobs, documents or affected applications. Track these separately. |
| Only invoices, licence counts or single sign-on logs are available | Procurement or identity reports | Volume, entitlement or sign-ins. Actual PDF users are unknown until better evidence is available. |

Ask the software owner to identify the person initiating the action. Record
one stable request ID, a locally pseudonymised actor key stable across both
weeks, actor type, workflow, agreement, result and timestamps. Do not copy
document contents. If identities are shared or unavailable, label the measure
accordingly. A customer receiving an offer and the employee generating it are
different populations.

For a real rollout, export the two weeks from an approved source on Mondays
after allowing for delayed data. Verify both periods are complete against
the source, including outages and missing partitions. Set complete only
after that check. The [sample job](examples/pdf_usage.py) supplies fixed dates
and complete=True for its known fixture. Schedule it externally with your
own end and as_of times. It ignores events received after as_of. Retain the
same cutoff on retries. Run per workflow and agreement and publish the resulting
aggregate with broker.send(summary). Restrict access to local exports.

## How this relates to D39

**Growth is a question for the owner.** Ask what changed. Did another team
start using the feature? Can staff still issue an offer if the service fails?
A thousand optional previews may have a simple fallback. One automated step
can block every mortgage even if it has no human users.

The [usage example](examples/pdf_usage.py) raises an independent signal.
It does not edit the supplier inventory. After confirming a dependency change,
the owner updates the catalogue. The catalogue integration sends a full
snapshot to [D39](packs/dora/D39.md), which compares the new use with the
approved use and can ask the model to interpret the difference. Risk owns
the approval record. No user-count threshold assigns regulatory criticality.

## Map an export without changing a sensor

A connector translates field names and types. It runs locally on a bounded
export. It does not sign in to a vendor, poll continuously or install a timer.

```sh
# Five assessed incidents. A scheduler supplies the D11 monthly tick separately.
sensors connect examples/connectors/tickets.yaml < examples/connectors/tickets.jsonl

# One complete supplier inventory with two functions
sensors connect examples/connectors/inventory.yaml \
  --metadata examples/connectors/inventory.json < packs/dora/inventory.csv
```

The [ticket map](examples/connectors/tickets.yaml) reads one JSON object per
line. The [inventory map](examples/connectors/inventory.yaml) groups one
CSV into a single list. Both are exercised by the existing DORA Docker demos.
Keep connector files separate from directories scanned for sensor rules.

- Set tenant and event in trusted YAML. Each envelope and data entry maps
  an output name on the left to a source key on the right. Only listed keys
  are selected. Mapping a nested object includes all its children.
- Plain names preserve the source type. CSV values are strings. Use
  `{field: timestamp, as: integer}` for seconds and
  `{field: succeeded, as: boolean}` for literal true or false. See the
  [PDF mapping](examples/connectors/pdf.yaml) and [schema](business_sensors/connector.schema.json).
- In snapshot mode the envelope and data come from the separate metadata
  JSON. Supply complete=true and an independently obtained row_count.
  A matching count cannot prove that the correct rows were exported.
- Input IDs must be unique in the batch and stable on retry. Submit in
  availability order across feeds. Mapping and envelope checks happen
  before sending. Domain validation remains the sensor's responsibility.

### Add a reader or send to a broker

```python
from business_sensors.connectors import Connector

def publish_assessments(broker):
    source = Connector("examples/connectors/tickets.yaml")
    with open("examples/connectors/tickets.jsonl") as stream:
        return source.send(stream, broker)
```

Pass a connected [broker adapter](BROKERS.md) and close it in the caller.
A transport failure may leave a partially published batch. Retry unchanged
events with the same IDs. To supply an enterprise reader, set format to
`catalogue` in your own mapping and use
`Connector(path, readers={"catalogue": read_catalogue})`. The trusted function
receives the input provided to events or send and yields dictionaries.
Keep credentials and network access in that function. The connector holds the
batch in memory. Split large feeds upstream without splitting a snapshot.
