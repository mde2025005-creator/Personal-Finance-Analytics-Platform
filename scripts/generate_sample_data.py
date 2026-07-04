from __future__ import annotations

import random
import uuid
from datetime import date, timedelta

import pandas as pd


EXPENSE_TEMPLATES = [
    ("Swiggy order", "Food", "UPI", 250, 1200),
    ("Zomato dinner", "Food", "UPI", 300, 1500),
    ("Amazon shopping", "Shopping", "Card", 800, 6000),
    ("Monthly house rent", "Rent", "Bank Transfer", 22000, 26000),
    ("Uber ride", "Travel", "UPI", 150, 900),
    ("Metro recharge", "Travel", "UPI", 200, 800),
    ("Udemy course", "Education", "Card", 500, 2500),
    ("Apollo pharmacy", "Medical", "UPI", 200, 3000),
    ("Netflix subscription", "Subscriptions", "Card", 499, 799),
    ("Electricity bill", "Bills", "UPI", 1200, 3500),
    ("SIP investment", "Savings", "Bank Transfer", 5000, 15000),
]


def generate_transactions(months: int = 6) -> pd.DataFrame:
    today = date.today().replace(day=1)
    rows = []
    for month_offset in range(months):
        month_start = today - timedelta(days=30 * month_offset)
        salary_date = month_start.replace(day=1)
        rows.append(
            {
                "date": salary_date.isoformat(),
                "transaction_id": str(uuid.uuid4()),
                "description": "Monthly salary",
                "amount": 85000,
                "type": "income",
                "category": "Income",
                "payment_mode": "Bank Transfer",
            }
        )

        for _ in range(random.randint(25, 38)):
            description, category, payment_mode, low, high = random.choice(EXPENSE_TEMPLATES)
            rows.append(
                {
                    "date": (month_start + timedelta(days=random.randint(0, 27))).isoformat(),
                    "transaction_id": str(uuid.uuid4()),
                    "description": description,
                    "amount": random.randint(low, high),
                    "type": "expense",
                    "category": category,
                    "payment_mode": payment_mode,
                }
            )

        if month_offset == 1:
            rows.append(
                {
                    "date": (month_start + timedelta(days=12)).isoformat(),
                    "transaction_id": str(uuid.uuid4()),
                    "description": "MacBook purchase",
                    "amount": 125000,
                    "type": "expense",
                    "category": "Shopping",
                    "payment_mode": "Card",
                }
            )

    return pd.DataFrame(rows).sort_values("date")


def main() -> None:
    df = generate_transactions()
    df.to_csv("data/sample_transactions.csv", index=False)
    print(f"Generated {len(df)} transactions at data/sample_transactions.csv")


if __name__ == "__main__":
    main()
