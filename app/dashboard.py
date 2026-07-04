from __future__ import annotations

from datetime import date

import pandas as pd
import plotly.express as px
import streamlit as st
from sklearn.linear_model import LinearRegression

from db import (
    authenticate_user,
    initialize_database,
    load_budgets,
    load_transactions,
    load_user_settings,
    load_user,
    save_budgets,
    save_user_settings,
    register_user,
    upsert_transactions,
)
from pdf_importer import read_transactions_pdf
from transactions import normalize_transactions, read_transactions_csv, stable_transaction_id
from categorizer import categorize_description


st.set_page_config(page_title="Personal Finance Analytics", layout="wide")


@st.cache_data(ttl=15)
def get_data(user_id: str) -> pd.DataFrame:
    df = load_transactions(user_id)
    df["transaction_date"] = pd.to_datetime(df["transaction_date"])
    df["amount"] = pd.to_numeric(df["amount"])
    return df


@st.cache_data(ttl=15)
def get_budgets(user_id: str) -> dict[str, float]:
    return load_budgets(user_id)


@st.cache_data(ttl=15)
def get_user_settings(user_id: str) -> dict[str, float | str]:
    return load_user_settings(user_id)


def refresh_data() -> None:
    get_data.clear()
    get_budgets.clear()
    get_user_settings.clear()


def render_auth_screen() -> None:
    st.title("Personal Finance Analytics")
    st.caption("Create an account, complete your profile, add transactions, and get analytics from your own data.")

    login_tab, register_tab = st.tabs(["Login", "Register"])

    with login_tab:
        with st.form("login_form"):
            username = st.text_input("Username")
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Login", type="primary")
            if submitted:
                account = authenticate_user(username, password)
                if account:
                    st.session_state["user_id"] = account["user_id"]
                    st.session_state["display_name"] = account["display_name"]
                    st.rerun()
                else:
                    st.error("Invalid username or password.")

    with register_tab:
        with st.form("register_form"):
            display_name = st.text_input("Full name")
            username = st.text_input("Username", key="register_username")
            password = st.text_input("Password", type="password", key="register_password")
            confirm_password = st.text_input("Confirm password", type="password")
            submitted = st.form_submit_button("Create account", type="primary")
            if submitted:
                if password != confirm_password:
                    st.error("Passwords do not match.")
                else:
                    try:
                        user_id = register_user(display_name, username, password)
                        st.session_state["user_id"] = user_id
                        st.session_state["display_name"] = display_name.strip()
                        st.success("Account created.")
                        st.rerun()
                    except Exception as exc:
                        st.error(str(exc))


def require_login() -> tuple[str, str]:
    user_id = st.session_state.get("user_id")
    if not user_id:
        render_auth_screen()
        st.stop()
        return "", ""

    account = load_user(str(user_id))
    if not account:
        st.session_state.clear()
        render_auth_screen()
        st.stop()
        return "", ""

    st.sidebar.write(f"Signed in as **{account['display_name']}**")
    st.sidebar.caption(f"@{account['username']}")
    if st.sidebar.button("Logout"):
        st.session_state.clear()
        st.rerun()
    return account["user_id"], account["display_name"]


def predict_next_month_expense(df: pd.DataFrame) -> float | None:
    expense_df = df[df["transaction_type"] == "expense"].copy()
    if expense_df.empty:
        return None

    monthly = (
        expense_df.set_index("transaction_date")
        .resample("MS")["amount"]
        .sum()
        .reset_index()
        .sort_values("transaction_date")
    )
    if len(monthly) < 3:
        return float(monthly["amount"].mean())

    monthly["month_index"] = range(len(monthly))
    model = LinearRegression()
    model.fit(monthly[["month_index"]], monthly["amount"])
    prediction = model.predict(pd.DataFrame({"month_index": [len(monthly)]}))[0]
    return max(float(prediction), 0.0)


def format_money(value: float, currency: str) -> str:
    return f"{currency} {value:,.0f}"


def round_budget(value: float) -> float:
    if value <= 1000:
        return round(value / 100) * 100
    return round(value / 500) * 500


def recommend_budgets_from_transactions(df: pd.DataFrame) -> dict[str, float]:
    if df.empty:
        return {}

    expense_df = df[df["transaction_type"] == "expense"].copy()
    if expense_df.empty:
        return {}

    expense_df["month"] = expense_df["transaction_date"].dt.to_period("M").astype(str)
    monthly_category = (
        expense_df.groupby(["month", "category"], as_index=False)["amount"]
        .sum()
        .groupby("category", as_index=False)["amount"]
        .mean()
    )

    recommendations = {}
    fixed_categories = {"Rent", "Savings"}
    for _, row in monthly_category.iterrows():
        category = str(row["category"])
        average_monthly_spend = float(row["amount"])
        buffer = 1.0 if category in fixed_categories else 1.10
        recommendations[category] = max(round_budget(average_monthly_spend * buffer), 0)

    return recommendations


def build_manual_transaction(
    transaction_date: date,
    description: str,
    amount: float,
    transaction_type: str,
    payment_mode: str,
    category: str,
) -> pd.DataFrame:
    categorized = categorize_description(description, category)
    final_category = category if category != "Auto" else categorized.category
    transaction_id = stable_transaction_id(transaction_date, description, amount, transaction_type)
    return pd.DataFrame(
        [
            {
                "transaction_id": transaction_id,
                "transaction_date": transaction_date,
                "description": description,
                "amount": abs(float(amount)),
                "transaction_type": transaction_type,
                "category": final_category,
                "payment_mode": payment_mode or "Manual",
                "is_subscription": categorized.is_subscription,
                "is_unusual": transaction_type == "expense"
                and abs(float(amount)) >= 25000
                and final_category not in {"Rent", "Savings"},
            }
        ]
    )


def render_overview(df: pd.DataFrame, budgets: dict[str, float], settings: dict[str, float | str]) -> None:
    currency = str(settings["currency"])
    configured_income = float(settings["monthly_income"])
    savings_target_percent = float(settings["savings_target_percent"])
    unusual_threshold = float(settings["unusual_transaction_threshold"])

    if df.empty:
        st.warning("No transactions found. Import a statement or add transactions manually to begin.")
        return

    month_options = sorted(df["transaction_date"].dt.to_period("M").astype(str).unique(), reverse=True)
    selected_month = st.sidebar.selectbox("Month", month_options)
    payment_modes = sorted(df["payment_mode"].dropna().unique())
    selected_modes = st.sidebar.multiselect("Payment mode", payment_modes, default=payment_modes)

    month_df = df[
        (df["transaction_date"].dt.to_period("M").astype(str) == selected_month)
        & (df["payment_mode"].isin(selected_modes))
    ]

    imported_income = month_df.loc[month_df["transaction_type"] == "income", "amount"].sum()
    income = imported_income if imported_income > 0 else configured_income
    income_source = "from imported income transactions" if imported_income > 0 else "from Profile Settings"
    expense_df = month_df[month_df["transaction_type"] == "expense"]
    expense = expense_df["amount"].sum()
    savings_rate = ((income - expense) / income * 100) if income else 0
    prediction = predict_next_month_expense(df)

    metric_cols = st.columns(4)
    metric_cols[0].metric("Monthly Income", format_money(income, currency), help=income_source)
    metric_cols[1].metric("Monthly Expense", format_money(expense, currency))
    metric_cols[2].metric("Savings Rate", f"{savings_rate:.1f}%")
    metric_cols[3].metric("Next Month Prediction", format_money(prediction or 0, currency))

    if income <= 0:
        st.info("Add an income transaction or enter monthly income in Profile Settings for savings recommendations.")

    category_spend = expense_df.groupby("category", as_index=False)["amount"].sum().sort_values("amount", ascending=False)
    daily_spend = expense_df.groupby("transaction_date", as_index=False)["amount"].sum()

    chart_cols = st.columns([1, 1])
    with chart_cols[0]:
        st.subheader("Category-wise Expense")
        if category_spend.empty:
            st.info("No expenses for selected filters.")
        else:
            st.plotly_chart(px.pie(category_spend, values="amount", names="category", hole=0.45), use_container_width=True)

    with chart_cols[1]:
        st.subheader("Daily Spending Trend")
        if daily_spend.empty:
            st.info("No daily spending data for selected filters.")
        else:
            st.plotly_chart(px.line(daily_spend, x="transaction_date", y="amount", markers=True), use_container_width=True)

    table_cols = st.columns([1, 1])
    with table_cols[0]:
        st.subheader("Top Spending Categories")
        st.dataframe(category_spend.head(5), use_container_width=True, hide_index=True)

    with table_cols[1]:
        st.subheader("Budget Alerts")
        alerts = []
        for _, row in category_spend.iterrows():
            limit = float(budgets.get(row["category"], budgets.get("Other", 0)))
            if limit and row["amount"] > limit:
                alerts.append(
                    {
                        "category": row["category"],
                        "spent": row["amount"],
                        "budget": limit,
                        "exceeded_by": row["amount"] - limit,
                    }
                )
        if alerts:
            st.dataframe(pd.DataFrame(alerts), use_container_width=True, hide_index=True)
        else:
            st.success("No budget limits exceeded for selected month.")

    st.subheader("Unusual Transactions")
    unusual = month_df[
        (month_df["transaction_type"] == "expense")
        & (month_df["amount"] >= unusual_threshold)
        & (~month_df["category"].isin(["Rent", "Savings"]))
    ].sort_values("amount", ascending=False)
    if unusual.empty:
        st.info("No unusual transactions detected.")
    else:
        st.dataframe(
            unusual[["transaction_date", "description", "amount", "category", "payment_mode"]],
            use_container_width=True,
            hide_index=True,
        )

    st.subheader("Subscription Tracking")
    subscriptions = df[df["is_subscription"]].sort_values("transaction_date", ascending=False)
    if subscriptions.empty:
        st.info("No recurring subscription candidates found.")
    else:
        st.dataframe(
            subscriptions[["transaction_date", "description", "amount", "category", "payment_mode"]],
            use_container_width=True,
            hide_index=True,
        )

    st.subheader("Savings Recommendation")
    target_savings = income * (savings_target_percent / 100)
    actual_savings = income - expense
    if income and actual_savings < target_savings:
        gap = target_savings - actual_savings
        st.warning(
            f"You are {format_money(gap, currency)} short of your {savings_target_percent:.0f}% savings target. "
            "Review high-spend non-essential categories first."
        )
    elif income:
        st.success("You are meeting your savings target for the selected month.")
    else:
        st.info("Income is missing, so savings recommendations are limited.")


def render_import(user_id: str) -> None:
    st.subheader("Import Transactions")
    st.caption("Imported transactions are stored only for the selected profile.")
    uploaded_file = st.file_uploader("Upload bank, UPI, card, or wallet statement", type=["csv", "pdf"])
    if uploaded_file:
        try:
            if uploaded_file.name.lower().endswith(".pdf"):
                normalized = read_transactions_pdf(uploaded_file)
            else:
                normalized = read_transactions_csv(uploaded_file)
            st.write(f"Detected {len(normalized)} valid transactions.")
            st.dataframe(normalized.head(20), use_container_width=True, hide_index=True)
            if st.button("Save imported transactions", type="primary"):
                row_count = upsert_transactions(normalized, user_id)
                refresh_data()
                st.success(f"Saved {row_count} rows. Existing transaction IDs are updated, not duplicated.")
        except Exception as exc:
            st.error(str(exc))

    st.subheader("Add Manual Transaction")
    with st.form("manual_transaction_form"):
        cols = st.columns([1, 2, 1, 1])
        transaction_date = cols[0].date_input("Date", value=date.today())
        description = cols[1].text_input("Description", placeholder="Coffee, salary, rent, medicine")
        amount = cols[2].number_input("Amount", min_value=0.0, step=100.0)
        transaction_type = cols[3].selectbox("Type", ["expense", "income"])

        cols = st.columns([1, 1])
        payment_mode = cols[0].selectbox("Payment mode", ["UPI", "Card", "Bank Transfer", "Cash", "Wallet", "Manual"])
        category = cols[1].selectbox(
            "Category",
            ["Auto", "Food", "Shopping", "Rent", "Travel", "Education", "Medical", "Entertainment", "Bills", "Savings", "Subscriptions", "Other"],
        )

        submitted = st.form_submit_button("Save transaction", type="primary")
        if submitted:
            if not description.strip() or amount <= 0:
                st.error("Description and amount are required.")
            else:
                manual_df = build_manual_transaction(transaction_date, description, amount, transaction_type, payment_mode, category)
                upsert_transactions(manual_df, user_id)
                refresh_data()
                st.success("Transaction saved.")


def render_transactions(df: pd.DataFrame) -> None:
    st.subheader("Transactions")
    search = st.text_input("Search description/category/payment mode")
    filtered = df.copy()
    if search:
        query = search.lower()
        filtered = filtered[
            filtered["description"].str.lower().str.contains(query, na=False)
            | filtered["category"].str.lower().str.contains(query, na=False)
            | filtered["payment_mode"].str.lower().str.contains(query, na=False)
        ]
    st.dataframe(
        filtered[
            [
                "transaction_date",
                "description",
                "amount",
                "transaction_type",
                "category",
                "payment_mode",
                "is_subscription",
                "is_unusual",
            ]
        ],
        use_container_width=True,
        hide_index=True,
    )


def render_budgets(user_id: str, budgets: dict[str, float], df: pd.DataFrame, settings: dict[str, float | str]) -> None:
    st.subheader("Monthly Budgets")
    st.caption("Budgets can be generated from your own transaction history and edited before saving.")
    st.info("Recommendation basis: average monthly spending per category from your saved expense transactions, plus a small buffer for flexible categories.")

    editor_key = f"budget_editor_df_{user_id}"
    if editor_key not in st.session_state:
        st.session_state[editor_key] = pd.DataFrame(
            [{"category": category, "monthly_limit": amount} for category, amount in sorted(budgets.items())]
        )

    if st.button("Generate recommended budget from my transactions"):
        recommendations = recommend_budgets_from_transactions(df)
        if not recommendations:
            st.warning("No expense transactions found yet. Import or add transactions before generating a recommended budget.")
        else:
            existing_categories = set(budgets.keys())
            all_categories = sorted(existing_categories | set(recommendations.keys()))
            st.session_state[editor_key] = pd.DataFrame(
                [
                    {
                        "category": category,
                        "monthly_limit": recommendations.get(category, budgets.get(category, 0)),
                    }
                    for category in all_categories
                ]
            )
            st.success("Recommended budget generated from your transaction history. Review and edit before saving.")

    edited = st.data_editor(
        st.session_state[editor_key],
        use_container_width=True,
        hide_index=True,
        num_rows="dynamic",
        column_config={"monthly_limit": st.column_config.NumberColumn("monthly_limit", min_value=0, step=500)},
    )
    if st.button("Save budgets", type="primary"):
        cleaned = {
            str(row["category"]).strip(): float(row["monthly_limit"])
            for _, row in edited.iterrows()
            if str(row["category"]).strip()
        }
        save_budgets(user_id, cleaned)
        st.session_state[editor_key] = edited
        refresh_data()
        st.success("Budgets saved.")


def render_profile_settings(user_id: str, settings: dict[str, float | str]) -> None:
    st.subheader("Profile Settings")
    st.caption("These values are entered by the selected user and are used when income is not present in imported transactions.")
    with st.form("profile_settings_form"):
        cols = st.columns(4)
        monthly_income = cols[0].number_input(
            "Monthly income",
            min_value=0.0,
            value=float(settings["monthly_income"]),
            step=1000.0,
        )
        savings_target_percent = cols[1].number_input(
            "Savings target %",
            min_value=0.0,
            max_value=100.0,
            value=float(settings["savings_target_percent"]),
            step=1.0,
        )
        unusual_threshold = cols[2].number_input(
            "Unusual transaction threshold",
            min_value=0.0,
            value=float(settings["unusual_transaction_threshold"]),
            step=1000.0,
        )
        currency = cols[3].text_input("Currency label", value=str(settings["currency"]))

        if st.form_submit_button("Save profile settings", type="primary"):
            save_user_settings(user_id, monthly_income, savings_target_percent, unusual_threshold, currency)
            refresh_data()
            st.success("Profile settings saved.")


def render_runbook() -> None:
    st.subheader("Runbook")
    st.code(
        """# 1. Start infrastructure
docker compose up -d

# 2. Start producer for a real user's exported CSV
python scripts\\kafka_producer.py --csv path\\to\\statement.csv --user aarav --loop

# 3. Start Spark streaming
powershell -ExecutionPolicy Bypass -File scripts\\run_spark_streaming.ps1

# 4. Start dashboard
streamlit run app\\dashboard.py""",
        language="powershell",
    )
    st.markdown(
        """
        This app supports two real-world ingestion modes:

        - Direct CSV upload from bank, UPI, card, or wallet exports.
        - Streaming ingestion through Kafka and Spark for engineering demonstration.
        - Profile-level isolation, so each user's transactions, budgets, and recommendations are separate.

        For production use, add authentication, encryption, secure secret storage, and bank-account integrations through approved APIs or user-uploaded statements.
        """
    )


initialize_database()

selected_user_id, selected_profile_name = require_login()
st.title("Personal Finance Analytics")
st.caption(f"Account: {selected_profile_name}")
df = get_data(selected_user_id)
budgets = get_budgets(selected_user_id)
settings = get_user_settings(selected_user_id)

if not bool(settings["profile_completed"]):
    st.warning("Complete Profile Settings before using analytics. Add transactions after that.")

tabs = st.tabs(["Overview", "Import", "Transactions", "Budgets", "Profile Settings", "Runbook"])
with tabs[0]:
    if bool(settings["profile_completed"]):
        render_overview(df, budgets, settings)
    else:
        st.info("Profile details are required before analysis can be generated.")
with tabs[1]:
    if bool(settings["profile_completed"]):
        render_import(selected_user_id)
    else:
        st.info("Complete Profile Settings before adding transactions.")
with tabs[2]:
    if bool(settings["profile_completed"]):
        render_transactions(df)
    else:
        st.info("Complete Profile Settings before viewing transactions.")
with tabs[3]:
    if bool(settings["profile_completed"]):
        render_budgets(selected_user_id, budgets, df, settings)
    else:
        st.info("Complete Profile Settings before setting budgets.")
with tabs[4]:
    render_profile_settings(selected_user_id, settings)
with tabs[5]:
    render_runbook()
