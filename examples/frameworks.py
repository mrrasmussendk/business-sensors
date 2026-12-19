"""Run one rule through two real frameworks with local, deterministic judgments."""
from pathlib import Path

from haystack import Pipeline, component
from langchain_core.runnables import RunnableLambda

from business_sensors import Event, Runtime, load_sensor
from business_sensors.adapters import haystack, langchain


@component
class TicketReview:
    @component.output_types(result=dict)
    def run(self, question: str, evidence: dict):
        return {"result": classify({"question": question, "evidence": evidence})}


def classify(payload):
    # Replace this local test double with structured model inference.
    assert "retention" in payload["question"]
    assert payload["evidence"] == {"notes": ["Please cancel."]}
    return {"risk": "critical"}


def main():
    spec = load_sensor(Path(__file__).parent / "sensors/retention.yaml")
    pipeline = Pipeline()
    pipeline.add_component("review", TicketReview())
    judges = {
        "langchain": langchain(RunnableLambda(classify)),
        "haystack": haystack(pipeline, component="review", output="review"),
    }
    for name, judge in judges.items():
        with Runtime([spec], model=judge, model_id=name) as runtime:
            runtime.ingest(Event("t", "ticket.opened", "demo", "A", 1, 1,
                                 {"text": "Please cancel.", "private": "omit"}))
            runtime.ingest(Event("u", "usage.changed", "demo", "A", 2, 2,
                                 {"drop_percent": 70}))
            findings = runtime.pending()
            assert len(findings) == 1 and findings[0]["severity"] == 3, findings
            print(name, findings[0]["issue"], findings[0]["severity"])


if __name__ == "__main__":
    main()
