from __future__ import annotations

import hashlib
from datetime import date
from typing import BinaryIO

import pandas as pd

from categorizer import categorize_description


COLUMN_ALIASES = {
    "date": ["date", "transaction_date", "txn_date", "value_date", "posted_date"],
    "transaction_id": ["transaction_id", "txn_id", "reference", "ref_no", "utr", "upi_ref", "id"],
    "description": ["description", "narration", "details", "merchant", "remarks", "particulars"],
    "amount": ["amount", "transaction_amount", "value"],
    "debit": ["debit", "withdrawal", "withdrawals", "paid", "outflow"],
    "credit": ["credit", "deposit", "deposits", "received", "inflow"],
    "type": ["type", "transaction_type", "dr_cr"],
    "category": ["category"],
    "payment_mode": ["payment_mode", "mode", "method", "channel"],
}


def normalize_column_name(name: str) -> str:
    return (
        str(name)
        .strip()
        .lower()
        .replace(" ", "_")
        .replace("-", "_")
        .replace("/", "_")
        .replace(".", "")
    )


def find_column(columns: list[str], logical_name: str) -> str | None:
    normalized_lookup = {normalize_column_name(column): column for column in columns}
    for alias in COLUMN_ALIASES[logical_name]:
        if alias in normalized_lookup:
            return normalized_lookup[alias]
    return None


def stable_transaction_id(transaction_date: date, description: str, amount: float, transaction_type: str) -> str:
    raw = f"{transaction_date.isoformat()}|{description.strip().lower()}|{amount:.2f}|{transaction_type}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def parse_amount(value) -> float:
    if pd.isna(value):
        return 0.0
    cleaned = (
        str(value)
        .replace(",", "")
        .replace("%", "")
        .replace("₹", "")
        .replace("Rs.", "")
        .replace("INR", "")
        .strip()
    )
    if cleaned in {"", "-", "--"}:
        return 0.0
    amount = pd.to_numeric(cleaned, errors="coerce")
    return 0.0 if pd.isna(amount) else float(amount)


def infer_transaction_type(row: pd.Series, amount: float, type_column: str | None) -> str:
    if type_column:
        raw_type = str(row.get(type_column, "")).strip().lower()
        if raw_type in {"income", "credit", "cr", "deposit", "received"}:
            return "income"
        if raw_type in {"expense", "debit", "dr", "withdrawal", "paid"}:
            return "expense"
    return "income" if amount > 0 else "expense"


def normalize_transactions(df: pd.DataFrame) -> pd.DataFrame:
    date_col = find_column(list(df.columns), "date")
    description_col = find_column(list(df.columns), "description")
    amount_col = find_column(list(df.columns), "amount")
    debit_col = find_column(list(df.columns), "debit")
    credit_col = find_column(list(df.columns), "credit")

    if not date_col or not description_col:
        raise ValueError("CSV must include date and description/narration columns.")
    if not amount_col and not (debit_col or credit_col):
        raise ValueError("CSV must include amount, or debit/credit columns.")

    id_col = find_column(list(df.columns), "transaction_id")
    type_col = find_column(list(df.columns), "type")
    category_col = find_column(list(df.columns), "category")
    payment_mode_col = find_column(list(df.columns), "payment_mode")

    rows = []
    for _, row in df.iterrows():
        transaction_date = pd.to_datetime(row[date_col], errors="coerce")
        if pd.isna(transaction_date):
            continue

        description = str(row[description_col]).strip()
        if not description or description.lower() == "nan":
            continue

        if amount_col:
            amount = parse_amount(row[amount_col])
            transaction_type = infer_transaction_type(row, amount, type_col)
        else:
            debit = parse_amount(row.get(debit_col, 0))
            credit = parse_amount(row.get(credit_col, 0))
            amount = credit if credit > 0 else -abs(debit)
            transaction_type = "income" if credit > 0 else "expense"

        absolute_amount = abs(float(amount))
        if absolute_amount == 0 or pd.isna(absolute_amount):
            continue

        fallback_category = str(row.get(category_col, "")).strip() if category_col else ""
        categorized = categorize_description(description, fallback_category or None)
        payment_mode = str(row.get(payment_mode_col, "Unknown")).strip() if payment_mode_col else "Unknown"
        if not payment_mode or payment_mode.lower() == "nan":
            payment_mode = "Unknown"

        txn_date = transaction_date.date()
        transaction_id = str(row.get(id_col, "")).strip() if id_col else ""
        if not transaction_id or transaction_id.lower() == "nan":
            transaction_id = stable_transaction_id(txn_date, description, absolute_amount, transaction_type)

        rows.append(
            {
                "transaction_id": transaction_id,
                "transaction_date": txn_date,
                "description": description,
                "amount": absolute_amount,
                "transaction_type": transaction_type,
                "category": categorized.category,
                "payment_mode": payment_mode,
                "is_subscription": categorized.is_subscription,
                "is_unusual": transaction_type == "expense"
                and absolute_amount >= 25000
                and categorized.category not in {"Rent", "Savings"},
            }
        )

    return pd.DataFrame(rows)


def read_transactions_csv(file: str | BinaryIO) -> pd.DataFrame:
    raw_df = pd.read_csv(file)
    return normalize_transactions(raw_df)
