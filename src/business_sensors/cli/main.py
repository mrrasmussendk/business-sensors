import argparse
import importlib
import json
import os
from pathlib import Path
import sys
from .projects import offline, project_path, read_answers, scaffold
from .. import ChatModel, Event, Runtime, backtest, load_sensors


def stream(source):
    for line in source:
        if line.strip():
            yield Event(**json.loads(line))


def main():
    if sys.argv[1:2] == ["connect"]:
        from ..connectors import main as connect
        return connect(sys.argv[2:])
    parser = argparse.ArgumentParser(description="Run YAML or trusted Python sensors with JSON Lines events.",
                                     epilog="Use sensors connect --help to map a source export.")
    parser.add_argument("mode", choices=["new","simulate","backtest","run","replay","validate"])
    parser.add_argument("program", help="YAML file, rule directory or trusted module:decorated_function")
    parser.add_argument("--events", type=Path, help="Override the offline fixture stream")
    parser.add_argument("--records", type=Path)
    parser.add_argument("--model-id", default="fixture-v1")
    parser.add_argument("--database", type=Path)
    parser.add_argument("--population", type=Path)
    parser.add_argument("--cutoff", type=int)
    parser.add_argument("--cost-per-call-micros", type=int, default=0)
    parser.add_argument("--against")
    parser.add_argument("--against-records", type=Path)
    parser.add_argument("--against-model-id")
    parser.add_argument("--live", action="store_true", help="Enable configured model calls in run mode")
    args = parser.parse_args()
    if args.against_records or args.against_model_id:
        if not args.against:
            parser.error("Provide --against to compare recordings or models")
    args.against_model_id = args.against_model_id or args.model_id
    if args.mode != "backtest" and (args.cutoff is not None or args.against or args.cost_per_call_micros):
        parser.error("Cutoff, comparison and price apply only to backtest")
    try:
        if args.mode == "new":
            print(scaffold(args.program))
            return
        if args.mode in ("simulate", "backtest"):
            return offline(args)
    except (OSError, ValueError, ImportError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    if args.events:
        parser.error("--events only applies to simulate and backtest")
    if args.mode=="replay" and (args.live or args.database):
        parser.error("Replay always uses a fresh offline host")
    if args.mode=="run" and (not args.database or args.population):
        parser.error("Run requires --database and does not score outcomes")
    if args.live and (args.records or args.model_id=="fixture-v1"):
        parser.error("Specify --model-id and omit --records for live calls")
    try:
        if ":" in args.program and not Path(args.program).exists() and args.mode != "validate":
            module, name = args.program.split(":", 1)
            specs = [getattr(importlib.import_module(module), name)]
        else:
            specs = load_sensors(project_path(args.program))
    except (ValueError, OSError, ImportError) as exc:
        parser.error(str(exc))
    if args.mode == "validate":
        for spec in specs:
            print(f"{spec.name} v{spec.version}: {', '.join(spec.topics)}")
        return
    if args.mode == "replay" and len(specs) != 1:
        parser.error("Replay one sensor file at a time")
    records = read_answers(None, args.records)
    if args.mode=="replay":
        population = None
        if args.population:
            rows = json.loads(args.population.read_text())
            population = {(r["tenant"],r["entity"]):r["positive"] for r in rows}
            if len(rows)!=len(population):
                parser.error("Duplicate population row")
        print(json.dumps(backtest(specs[0],stream(sys.stdin),records=records,model_id=args.model_id,
                                  population=population),indent=2))
    else:
        model = None
        if args.live:
            model = ChatModel(os.environ["SENSOR_ENDPOINT"],args.model_id,
                              token=os.getenv("SENSOR_TOKEN"))
        with Runtime(specs,str(args.database),records=records,model=model,model_id=args.model_id) as host:
            for event in stream(sys.stdin):
                for r in host.ingest(event):
                    print(json.dumps(r),flush=True)


if __name__=="__main__":
    main()
