from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import pandas as pd
from kafka import KafkaProducer
from kafka.errors import NoBrokersAvailable


def build_producer(bootstrap_servers: str, retries: int = 30, delay_seconds: float = 5.0) -> KafkaProducer:
    for attempt in range(1, retries + 1):
        try:
            return KafkaProducer(
                bootstrap_servers=bootstrap_servers,
                value_serializer=lambda value: json.dumps(value, default=str).encode("utf-8"),
                key_serializer=lambda value: str(value).encode("utf-8"),
            )
        except NoBrokersAvailable:
            print(
                f"Kafka broker not ready at {bootstrap_servers}. "
                f"Retrying {attempt}/{retries} in {delay_seconds:.0f}s..."
            )
            time.sleep(delay_seconds)

    raise RuntimeError(f"Kafka broker was not available at {bootstrap_servers} after {retries} retries.")


def stream_csv(csv_path: Path, producer: KafkaProducer, topic: str, delay_seconds: float, loop: bool) -> None:
    while True:
        df = pd.read_csv(csv_path)
        for row in df.to_dict(orient="records"):
            transaction_id = row["transaction_id"]
            producer.send(topic, key=transaction_id, value=row)
            producer.flush()
            print(f"sent transaction_id={transaction_id}")
            time.sleep(delay_seconds)

        if not loop:
            break


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Stream transaction CSV rows into Kafka.")
    parser.add_argument("--csv", required=True, help="Path to the user's transaction CSV.")
    parser.add_argument("--topic", default="transactions", help="Kafka topic name.")
    parser.add_argument("--user", required=True, help="User/profile ID that owns these streamed transactions.")
    parser.add_argument("--bootstrap-servers", default="localhost:9092", help="Kafka bootstrap servers.")
    parser.add_argument("--delay", type=float, default=1.0, help="Delay between events in seconds.")
    parser.add_argument("--loop", action="store_true", help="Continuously replay the CSV.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    producer = build_producer(args.bootstrap_servers)
    df = pd.read_csv(args.csv)
    df["user_id"] = args.user.strip().lower().replace(" ", "-")
    temp_csv = Path(".tmp") / "kafka_input_with_user.csv"
    temp_csv.parent.mkdir(exist_ok=True)
    df.to_csv(temp_csv, index=False)
    stream_csv(temp_csv, producer, args.topic, args.delay, args.loop)


if __name__ == "__main__":
    main()
