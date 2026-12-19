"""Run from the project root using python -m examples.worker redis."""
import argparse
import json
from pathlib import Path
import os
from business_sensors import Runtime, load_sensors
from business_sensors.brokers import Kafka, RabbitMQ, RedisStreams, run_worker
from .retention import adoption


def connect(kind):
    source, target = "sensor.events", "sensor.findings"
    if kind == "kafka":
        return Kafka.connect(os.getenv("KAFKA_SERVERS","localhost:9092"),source,target,
                             group="adoption")
    if kind == "rabbitmq":
        return RabbitMQ.connect(os.getenv("AMQP_URL","amqp://guest:guest@localhost:5672/%2F"),
                                source,target)
    return RedisStreams.connect(os.getenv("REDIS_URL","redis://localhost:6379/0"),
                                source,target,group="adoption",consumer="worker-1")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("broker", choices=["redis","kafka","rabbitmq"])
    parser.add_argument("--rules", type=Path, help="YAML file or directory")
    parser.add_argument("--records", type=Path, help="Recorded judgments")
    parser.add_argument("--database", type=Path)
    args = parser.parse_args()
    specs = load_sensors(args.rules) if args.rules else [adoption]
    records = json.loads(args.records.read_text()) if args.records else {}
    with Runtime(specs, args.database or args.broker + ".db", records=records) as runtime:
        run_worker(runtime,connect(args.broker),on_result=lambda r: print(r,flush=True))
