from __future__ import annotations

import argparse
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "app"))

from db import create_user, upsert_transactions
from transactions import read_transactions_csv


def load(csv_path: str, user: str) -> None:
    user_id = create_user(user)
    df = read_transactions_csv(csv_path)
    row_count = upsert_transactions(df, user_id)
    print(f"Loaded or updated {row_count} rows in PostgreSQL for profile '{user}'.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Load transaction CSV rows directly into PostgreSQL.")
    parser.add_argument("--csv", required=True)
    parser.add_argument("--user", required=True)
    args = parser.parse_args()
    load(args.csv, args.user)


if __name__ == "__main__":
    main()
