from __future__ import annotations

import hashlib
import os
import secrets

import pandas as pd
from sqlalchemy import create_engine, text


DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg2://finance_user:finance_pass@localhost:5432/personal_finance",
)

DEFAULT_BUDGETS = {
    "Food": 12000,
    "Shopping": 10000,
    "Rent": 25000,
    "Travel": 8000,
    "Education": 6000,
    "Medical": 5000,
    "Entertainment": 5000,
    "Bills": 7000,
    "Savings": 15000,
    "Subscriptions": 3000,
    "Other": 4000,
}

def get_engine():
    return create_engine(DATABASE_URL)


def hash_password(password: str, salt: str | None = None) -> str:
    password_salt = salt or secrets.token_hex(16)
    password_hash = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        password_salt.encode("utf-8"),
        120000,
    ).hex()
    return f"{password_salt}${password_hash}"


def verify_password(password: str, stored_hash: str | None) -> bool:
    if not stored_hash or "$" not in stored_hash:
        return False
    salt, expected_hash = stored_hash.split("$", 1)
    return hash_password(password, salt).split("$", 1)[1] == expected_hash


def initialize_database() -> None:
    ddl = """
        CREATE TABLE IF NOT EXISTS users (
            user_id TEXT PRIMARY KEY,
            display_name TEXT NOT NULL,
            email TEXT,
            password_hash TEXT,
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

        CREATE INDEX IF NOT EXISTS idx_transactions_date ON transactions(transaction_date);
        CREATE INDEX IF NOT EXISTS idx_transactions_category ON transactions(category);
        CREATE INDEX IF NOT EXISTS idx_transactions_type ON transactions(transaction_type);
        CREATE INDEX IF NOT EXISTS idx_transactions_user ON transactions(user_id);

        CREATE TABLE IF NOT EXISTS budgets (
            category TEXT PRIMARY KEY,
            monthly_limit NUMERIC(12, 2) NOT NULL CHECK (monthly_limit >= 0),
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS user_budgets (
            user_id TEXT NOT NULL REFERENCES users(user_id),
            category TEXT NOT NULL,
            monthly_limit NUMERIC(12, 2) NOT NULL CHECK (monthly_limit >= 0),
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (user_id, category)
        );

        CREATE TABLE IF NOT EXISTS user_settings (
            user_id TEXT PRIMARY KEY REFERENCES users(user_id),
            monthly_income NUMERIC(12, 2) NOT NULL DEFAULT 0,
            savings_target_percent NUMERIC(5, 2) NOT NULL DEFAULT 20,
            unusual_transaction_threshold NUMERIC(12, 2) NOT NULL DEFAULT 25000,
            currency TEXT NOT NULL DEFAULT 'Rs.',
            profile_completed BOOLEAN NOT NULL DEFAULT FALSE,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
    """
    engine = get_engine()
    with engine.begin() as connection:
        connection.execute(text(ddl))
        connection.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS email TEXT"))
        connection.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS password_hash TEXT"))
        connection.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email ON users (LOWER(email)) WHERE email IS NOT NULL"))
        connection.execute(text("ALTER TABLE transactions ADD COLUMN IF NOT EXISTS user_id TEXT"))
        connection.execute(text("ALTER TABLE user_settings ADD COLUMN IF NOT EXISTS profile_completed BOOLEAN NOT NULL DEFAULT FALSE"))
        connection.execute(text("DELETE FROM transactions WHERE user_id IS NULL OR user_id = 'default'"))
        connection.execute(text("DELETE FROM user_budgets WHERE user_id = 'default'"))
        connection.execute(text("DELETE FROM users WHERE user_id = 'default'"))
        connection.execute(
            text(
                """
                DELETE FROM transactions old_row
                WHERE old_row.transaction_id NOT LIKE old_row.user_id || ':%'
                  AND EXISTS (
                      SELECT 1
                      FROM transactions new_row
                      WHERE new_row.transaction_id = old_row.user_id || ':' || old_row.transaction_id
                  )
                """
            )
        )
        connection.execute(
            text(
                """
                UPDATE transactions
                SET transaction_id = user_id || ':' || transaction_id
                WHERE transaction_id NOT LIKE user_id || ':%'
                """
            )
        )
        for category, monthly_limit in DEFAULT_BUDGETS.items():
            connection.execute(
                text(
                    """
                    INSERT INTO budgets (category, monthly_limit)
                    VALUES (:category, :monthly_limit)
                    ON CONFLICT (category) DO NOTHING
                    """
                ),
                {"category": category, "monthly_limit": monthly_limit},
            )


def load_users() -> pd.DataFrame:
    initialize_database()
    return pd.read_sql(
        "SELECT user_id, display_name, created_at FROM users WHERE user_id <> 'default' ORDER BY display_name",
        get_engine(),
    )


def normalize_user_id(value: str) -> str:
    user_id = value.lower().replace(" ", "-").replace("_", "-")
    return "".join(character for character in user_id if character.isalnum() or character == "-")


def register_user(display_name: str, username: str, password: str) -> str:
    initialize_database()
    cleaned_name = display_name.strip()
    cleaned_username = username.strip().lower()
    if not cleaned_name:
        raise ValueError("Display name is required.")
    if not cleaned_username:
        raise ValueError("Username is required.")
    if not cleaned_username.replace("-", "").replace("_", "").isalnum():
        raise ValueError("Username can contain letters, numbers, hyphen, or underscore only.")
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters.")
    existing = pd.read_sql(
        "SELECT user_id FROM users WHERE LOWER(email) = LOWER(%(username)s)",
        get_engine(),
        params={"username": cleaned_username},
    )
    if not existing.empty:
        raise ValueError("An account with this username already exists.")

    base_user_id = normalize_user_id(cleaned_username)
    user_id = base_user_id
    suffix = 2
    while not pd.read_sql(
        "SELECT user_id FROM users WHERE user_id = %(user_id)s",
        get_engine(),
        params={"user_id": user_id},
    ).empty:
        user_id = f"{base_user_id}-{suffix}"
        suffix += 1
    if not user_id:
        raise ValueError("Display name must include letters or numbers.")
    password_hash = hash_password(password)
    with get_engine().begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO users (user_id, display_name, email, password_hash)
                VALUES (:user_id, :display_name, :username, :password_hash)
                """
            ),
            {
                "user_id": user_id,
                "display_name": cleaned_name,
                "username": cleaned_username,
                "password_hash": password_hash,
            },
        )
        for category, monthly_limit in DEFAULT_BUDGETS.items():
            connection.execute(
                text(
                    """
                    INSERT INTO user_budgets (user_id, category, monthly_limit)
                    VALUES (:user_id, :category, :monthly_limit)
                    ON CONFLICT (user_id, category) DO NOTHING
                    """
                ),
                {"user_id": user_id, "category": category, "monthly_limit": monthly_limit},
            )
        connection.execute(
            text(
                """
                INSERT INTO user_settings (user_id)
                VALUES (:user_id)
                ON CONFLICT (user_id) DO NOTHING
                """
            ),
            {"user_id": user_id},
        )
    return user_id


def authenticate_user(username: str, password: str) -> dict[str, str] | None:
    initialize_database()
    df = pd.read_sql(
        """
        SELECT user_id, display_name, email, password_hash
        FROM users
        WHERE LOWER(email) = LOWER(%(username)s)
        """,
        get_engine(),
        params={"username": username.strip()},
    )
    if df.empty:
        return None
    row = df.iloc[0]
    if not verify_password(password, row["password_hash"]):
        return None
    return {
        "user_id": str(row["user_id"]),
        "display_name": str(row["display_name"]),
        "username": str(row["email"]),
    }


def load_user(user_id: str) -> dict[str, str] | None:
    initialize_database()
    df = pd.read_sql(
        "SELECT user_id, display_name, email FROM users WHERE user_id = %(user_id)s",
        get_engine(),
        params={"user_id": user_id},
    )
    if df.empty:
        return None
    row = df.iloc[0]
    return {
        "user_id": str(row["user_id"]),
        "display_name": str(row["display_name"]),
        "username": str(row["email"]),
    }


def create_user(display_name: str) -> str:
    return register_user(display_name, normalize_user_id(display_name), secrets.token_urlsafe(12))


def ensure_user(user_id: str, display_name: str | None = None) -> None:
    initialize_database()
    cleaned_user_id = user_id.strip()
    if not cleaned_user_id:
        raise ValueError("User ID is required.")
    with get_engine().begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO users (user_id, display_name)
                VALUES (:user_id, :display_name)
                ON CONFLICT (user_id) DO NOTHING
                """
            ),
            {"user_id": cleaned_user_id, "display_name": display_name or cleaned_user_id},
        )
        for category, monthly_limit in DEFAULT_BUDGETS.items():
            connection.execute(
                text(
                    """
                    INSERT INTO user_budgets (user_id, category, monthly_limit)
                    VALUES (:user_id, :category, :monthly_limit)
                    ON CONFLICT (user_id, category) DO NOTHING
                    """
                ),
                {"user_id": cleaned_user_id, "category": category, "monthly_limit": monthly_limit},
            )
        connection.execute(
            text(
                """
                INSERT INTO user_settings (user_id)
                VALUES (:user_id)
                ON CONFLICT (user_id) DO NOTHING
                """
            ),
            {"user_id": cleaned_user_id},
        )


def load_transactions(user_id: str) -> pd.DataFrame:
    query = """
        SELECT
            transaction_id,
            user_id,
            transaction_date,
            description,
            amount,
            transaction_type,
            category,
            payment_mode,
            is_subscription,
            is_unusual,
            created_at
        FROM transactions
        WHERE user_id = %(user_id)s
        ORDER BY transaction_date DESC, created_at DESC
    """
    try:
        initialize_database()
        return pd.read_sql(query, get_engine(), params={"user_id": user_id})
    except Exception:
        return empty_transactions()


def upsert_transactions(df: pd.DataFrame, user_id: str) -> int:
    if df.empty:
        return 0

    initialize_database()
    rows = []
    for row in df.to_dict(orient="records"):
        row["user_id"] = user_id
        row["transaction_id"] = f"{user_id}:{row['transaction_id']}"
        rows.append(row)
    insert_sql = text(
        """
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
        VALUES (
            :transaction_id,
            :user_id,
            :transaction_date,
            :description,
            :amount,
            :transaction_type,
            :category,
            :payment_mode,
            :is_subscription,
            :is_unusual
        )
        ON CONFLICT (transaction_id) DO UPDATE SET
            user_id = EXCLUDED.user_id,
            transaction_date = EXCLUDED.transaction_date,
            description = EXCLUDED.description,
            amount = EXCLUDED.amount,
            transaction_type = EXCLUDED.transaction_type,
            category = EXCLUDED.category,
            payment_mode = EXCLUDED.payment_mode,
            is_subscription = EXCLUDED.is_subscription,
            is_unusual = EXCLUDED.is_unusual
        """
    )
    with get_engine().begin() as connection:
        result = connection.execute(insert_sql, rows)
    return int(result.rowcount or 0)


def load_budgets(user_id: str) -> dict[str, float]:
    try:
        initialize_database()
        df = pd.read_sql(
            "SELECT category, monthly_limit FROM user_budgets WHERE user_id = %(user_id)s ORDER BY category",
            get_engine(),
            params={"user_id": user_id},
        )
        if not df.empty:
            return {row["category"]: float(row["monthly_limit"]) for _, row in df.iterrows()}
    except Exception:
        pass
    return DEFAULT_BUDGETS.copy()


def save_budgets(user_id: str, budgets: dict[str, float]) -> None:
    initialize_database()
    sql = text(
        """
        INSERT INTO user_budgets (user_id, category, monthly_limit, updated_at)
        VALUES (:user_id, :category, :monthly_limit, CURRENT_TIMESTAMP)
        ON CONFLICT (user_id, category) DO UPDATE SET
            monthly_limit = EXCLUDED.monthly_limit,
            updated_at = CURRENT_TIMESTAMP
        """
    )
    with get_engine().begin() as connection:
        for category, monthly_limit in budgets.items():
            connection.execute(
                sql,
                {"user_id": user_id, "category": category, "monthly_limit": float(monthly_limit)},
            )


def load_user_settings(user_id: str) -> dict[str, float | str]:
    initialize_database()
    with get_engine().begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO user_settings (user_id)
                VALUES (:user_id)
                ON CONFLICT (user_id) DO NOTHING
                """
            ),
            {"user_id": user_id},
        )
    df = pd.read_sql(
        """
        SELECT monthly_income, savings_target_percent, unusual_transaction_threshold, currency, profile_completed
        FROM user_settings
        WHERE user_id = %(user_id)s
        """,
        get_engine(),
        params={"user_id": user_id},
    )
    if df.empty:
        return {
            "monthly_income": 0.0,
            "savings_target_percent": 20.0,
            "unusual_transaction_threshold": 25000.0,
            "currency": "Rs.",
            "profile_completed": False,
        }
    row = df.iloc[0]
    return {
        "monthly_income": float(row["monthly_income"]),
        "savings_target_percent": float(row["savings_target_percent"]),
        "unusual_transaction_threshold": float(row["unusual_transaction_threshold"]),
        "currency": str(row["currency"]),
        "profile_completed": bool(row["profile_completed"]),
    }


def save_user_settings(
    user_id: str,
    monthly_income: float,
    savings_target_percent: float,
    unusual_transaction_threshold: float,
    currency: str,
) -> None:
    initialize_database()
    with get_engine().begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO user_settings (
                    user_id,
                    monthly_income,
                    savings_target_percent,
                    unusual_transaction_threshold,
                    currency,
                    profile_completed,
                    updated_at
                )
                VALUES (
                    :user_id,
                    :monthly_income,
                    :savings_target_percent,
                    :unusual_transaction_threshold,
                    :currency,
                    TRUE,
                    CURRENT_TIMESTAMP
                )
                ON CONFLICT (user_id) DO UPDATE SET
                    monthly_income = EXCLUDED.monthly_income,
                    savings_target_percent = EXCLUDED.savings_target_percent,
                    unusual_transaction_threshold = EXCLUDED.unusual_transaction_threshold,
                    currency = EXCLUDED.currency,
                    profile_completed = TRUE,
                    updated_at = CURRENT_TIMESTAMP
                """
            ),
            {
                "user_id": user_id,
                "monthly_income": float(monthly_income),
                "savings_target_percent": float(savings_target_percent),
                "unusual_transaction_threshold": float(unusual_transaction_threshold),
                "currency": currency.strip() or "Rs.",
            },
        )


def empty_transactions() -> pd.DataFrame:
    return pd.DataFrame(
        columns=[
            "transaction_id",
            "user_id",
            "transaction_date",
            "description",
            "amount",
            "transaction_type",
            "category",
            "payment_mode",
            "is_subscription",
            "is_unusual",
            "created_at",
        ]
    )
