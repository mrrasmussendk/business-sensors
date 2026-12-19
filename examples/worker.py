"""Run from the project root using python -m examples.worker redis."""
import argparse
import os
from business_sensors import Runtime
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
    args = parser.parse_args()
    with Runtime([adoption],args.broker+".db") as runtime:
        run_worker(runtime,connect(args.broker),on_result=lambda r: print(r,flush=True))
