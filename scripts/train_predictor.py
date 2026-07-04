from __future__ import annotations

import argparse

import pandas as pd
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error
from sklearn.model_selection import train_test_split


def train(csv_path: str) -> None:
    df = pd.read_csv(csv_path, parse_dates=["date"])
    expense_df = df[df["type"] == "expense"].copy()
    monthly = (
        expense_df.set_index("date")
        .resample("MS")["amount"]
        .sum()
        .reset_index()
        .sort_values("date")
    )
    monthly["month_index"] = range(len(monthly))

    if len(monthly) < 4:
        print("Need at least 4 months of data for a useful train/test split.")
        print(monthly)
        return

    x_train, x_test, y_train, y_test = train_test_split(
        monthly[["month_index"]],
        monthly["amount"],
        test_size=0.25,
        shuffle=False,
    )
    model = LinearRegression()
    model.fit(x_train, y_train)
    predictions = model.predict(x_test)
    mae = mean_absolute_error(y_test, predictions)
    next_month = model.predict(pd.DataFrame({"month_index": [len(monthly)]}))[0]

    print(f"Monthly expense MAE: Rs. {mae:,.2f}")
    print(f"Predicted next month expense: Rs. {max(next_month, 0):,.2f}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Train a simple future expense predictor.")
    parser.add_argument("--csv", default="data/sample_transactions.csv")
    args = parser.parse_args()
    train(args.csv)


if __name__ == "__main__":
    main()
