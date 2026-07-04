from __future__ import annotations

import os

import psycopg2
from pyspark.sql import DataFrame, SparkSession
from pyspark.sql.functions import (
    abs as spark_abs,
    coalesce,
    col,
    concat,
    from_json,
    lit,
    lower,
    to_date,
    when,
)
from pyspark.sql.types import DoubleType, StringType, StructField, StructType


KAFKA_BOOTSTRAP_SERVERS = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
KAFKA_TOPIC = os.getenv("KAFKA_TOPIC", "transactions")
POSTGRES_URL = os.getenv("POSTGRES_URL", "jdbc:postgresql://localhost:5432/personal_finance")
POSTGRES_HOST = os.getenv("POSTGRES_HOST", "localhost")
POSTGRES_PORT = int(os.getenv("POSTGRES_PORT", "5432"))
POSTGRES_DB = os.getenv("POSTGRES_DB", "personal_finance")
POSTGRES_USER = os.getenv("POSTGRES_USER", "finance_user")
POSTGRES_PASSWORD = os.getenv("POSTGRES_PASSWORD", "finance_pass")
CHECKPOINT_LOCATION = os.getenv("CHECKPOINT_LOCATION", "checkpoints/personal_finance_stream")


CATEGORY_KEYWORDS = {
    "Food": ["swiggy", "zomato", "restaurant", "cafe", "pizza", "food", "tea", "coffee"],
    "Shopping": ["amazon", "flipkart", "myntra", "shopping", "store", "stores", "mall", "trade"],
    "Rent": ["rent", "landlord", "housing"],
    "Travel": ["uber", "ola", "metro", "irctc", "flight", "hotel", "travel", "fuel", "petrol pump", "petrol"],
    "Education": ["course", "udemy", "college", "tuition", "book", "exam"],
    "Medical": ["hospital", "pharmacy", "doctor", "medical", "clinic", "medicare", "dr "],
    "Subscriptions": ["subscription", "netflix", "spotify", "prime", "hotstar", "adobe", "openai", "openal"],
    "Entertainment": ["movie", "game"],
    "Bills": ["electricity", "water", "wifi", "broadband", "mobile", "bill", "gas"],
    "Savings": ["sip", "mutual fund", "fd", "deposit", "savings"],
}

SUBSCRIPTION_KEYWORDS = ["netflix", "spotify", "prime", "hotstar", "adobe", "subscription"]


schema = StructType(
    [
        StructField("date", StringType(), False),
        StructField("transaction_id", StringType(), False),
        StructField("description", StringType(), False),
        StructField("amount", DoubleType(), False),
        StructField("type", StringType(), False),
        StructField("category", StringType(), True),
        StructField("payment_mode", StringType(), False),
        StructField("user_id", StringType(), True),
    ]
)


def create_spark() -> SparkSession:
    return (
        SparkSession.builder.appName("PersonalFinanceStreaming")
        .config("spark.sql.shuffle.partitions", "2")
        .getOrCreate()
    )


def contains_any(text_column, keywords: list[str]):
    condition = lit(False)
    for keyword in keywords:
        condition = condition | text_column.contains(keyword)
    return condition


def category_expression(description_column, fallback_column):
    expression = None
    for category, keywords in CATEGORY_KEYWORDS.items():
        condition = contains_any(description_column, keywords)
        expression = when(condition, lit(category)) if expression is None else expression.when(condition, lit(category))
    return expression.otherwise(coalesce(fallback_column, lit("Other")))


def transform_transactions(raw_df: DataFrame) -> DataFrame:
    parsed = raw_df.select(from_json(col("value").cast("string"), schema).alias("data")).select("data.*")

    normalized_description = lower(coalesce(col("description"), lit("")))
    cleaned = (
        parsed.withColumn("transaction_date", to_date(col("date")))
        .withColumn("user_id", coalesce(col("user_id"), lit("unknown-user")))
        .withColumn("stored_transaction_id", concat(col("user_id"), lit(":"), col("transaction_id")))
        .withColumn("transaction_type", lower(col("type")))
        .withColumn("category", category_expression(normalized_description, col("category")))
        .withColumn("payment_mode", coalesce(col("payment_mode"), lit("unknown")))
        .withColumn("is_subscription", contains_any(normalized_description, SUBSCRIPTION_KEYWORDS))
        .withColumn(
            "is_unusual",
            (col("transaction_type") == lit("expense"))
            & (spark_abs(col("amount")) >= lit(25000))
            & (~col("category").isin("Rent", "Savings")),
        )
        .select(
            col("stored_transaction_id").alias("transaction_id"),
            "user_id",
            "transaction_date",
            "description",
            spark_abs(col("amount")).alias("amount"),
            "transaction_type",
            "category",
            "payment_mode",
            "is_subscription",
            "is_unusual",
        )
    )
    return cleaned.dropDuplicates(["transaction_id"])


def write_batch(batch_df: DataFrame, batch_id: int) -> None:
    if batch_df.rdd.isEmpty():
        return

    rows = [tuple(row) for row in batch_df.collect()]
    migrate_sql = """
        CREATE TABLE IF NOT EXISTS users (
            user_id TEXT PRIMARY KEY,
            display_name TEXT NOT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS transactions (
            transaction_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL REFERENCES users(user_id),
            transaction_date DATE NOT NULL,
            description TEXT NOT NULL,
            amount NUMERIC(12, 2) NOT NULL,
            transaction_type TEXT NOT NULL CHECK (transaction_type IN ('income', 'expense')),
            category TEXT NOT NULL,
            payment_mode TEXT NOT NULL,
            is_subscription BOOLEAN NOT NULL DEFAULT FALSE,
            is_unusual BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        ALTER TABLE transactions
        ADD COLUMN IF NOT EXISTS user_id TEXT;

        CREATE INDEX IF NOT EXISTS idx_transactions_user ON transactions(user_id);
    """
    insert_sql = """
        INSERT INTO transactions (
            transaction_id,
            user_id,
            transaction_date,
            description,
            amount,
            transaction_type,
            category,
            payment_mode,
            is_subscription,
            is_unusual
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (transaction_id) DO NOTHING
    """

    with psycopg2.connect(
        host=POSTGRES_HOST,
        port=POSTGRES_PORT,
        dbname=POSTGRES_DB,
        user=POSTGRES_USER,
        password=POSTGRES_PASSWORD,
    ) as connection:
        with connection.cursor() as cursor:
            cursor.execute(migrate_sql)
            cursor.executemany(
                """
                INSERT INTO users (user_id, display_name)
                VALUES (%s, %s)
                ON CONFLICT (user_id) DO NOTHING
                """,
                sorted({(row[1], row[1]) for row in rows}),
            )
            cursor.executemany(insert_sql, rows)

    print(f"wrote batch_id={batch_id}, rows={len(rows)}")


def main() -> None:
    spark = create_spark()
    spark.sparkContext.setLogLevel("WARN")

    kafka_df = (
        spark.readStream.format("kafka")
        .option("kafka.bootstrap.servers", KAFKA_BOOTSTRAP_SERVERS)
        .option("subscribe", KAFKA_TOPIC)
        .option("startingOffsets", "latest")
        .load()
    )

    query = (
        transform_transactions(kafka_df)
        .writeStream.foreachBatch(write_batch)
        .option("checkpointLocation", CHECKPOINT_LOCATION)
        .outputMode("append")
        .start()
    )
    query.awaitTermination()


if __name__ == "__main__":
    main()
