import argparse
import importlib
import json
import os
from pathlib import Path
import sys
from . import ChatModel, Event, Runtime, backtest


def stream(source):
    for line in source:
        if line.strip():
            yield Event(**json.loads(line))


def main():
    parser = argparse.ArgumentParser(description="Run trusted Python sensors with JSON Lines events.")
    parser.add_argument("mode", choices=["run","replay"])
    parser.add_argument("program", help="Importable module:decorated_function")
    parser.add_argument("--records", type=Path)
    parser.add_argument("--model-id", default="fixture-v1")
    parser.add_argument("--database", type=Path)
    parser.add_argument("--population", type=Path)
    parser.add_argument("--live", action="store_true", help="Enable configured model calls in run mode")
    args = parser.parse_args()
    if args.mode=="replay" and (args.live or args.database):
        parser.error("Replay always uses a fresh offline host")
    if args.mode=="run" and (not args.database or args.population):
        parser.error("Run requires --database and does not score outcomes")
    if args.live and (args.records or args.model_id=="fixture-v1"):
        parser.error("Specify --model-id and omit --records for live calls")
    module, name = args.program.split(":",1)
    spec = getattr(importlib.import_module(module),name)
    records = json.loads(args.records.read_text()) if args.records else {}
    if args.mode=="replay":
        population = None
        if args.population:
            rows = json.loads(args.population.read_text())
            population = {(r["tenant"],r["entity"]):r["positive"] for r in rows}
            if len(rows)!=len(population):
                parser.error("Duplicate population row")
        print(json.dumps(backtest(spec,stream(sys.stdin),records=records,model_id=args.model_id,
                                  population=population),indent=2))
    else:
        model = None
        if args.live:
            model = ChatModel(os.environ["SENSOR_ENDPOINT"],args.model_id,
                              token=os.getenv("SENSOR_TOKEN"))
        with Runtime([spec],str(args.database),records=records,model=model,model_id=args.model_id) as host:
            for event in stream(sys.stdin):
                for r in host.ingest(event):
                    print(json.dumps(r),flush=True)


if __name__=="__main__":
    main()
