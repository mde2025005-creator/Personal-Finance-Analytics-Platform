# Real-Time Personal Finance Analytics Platform

An interview-ready data engineering project that ingests user-provided bank/UPI/card transactions, streams optional CSV data through Kafka, processes transactions with Spark Structured Streaming, stores clean analytics-ready data in PostgreSQL, and displays insights in a Streamlit dashboard.

The app supports practical personal use through username/password registration, profile setup, direct CSV/PDF upload, scanned PDF OCR import, manual transaction entry, user-entered profile settings, editable budgets, and transaction search.

## Problem Statement

People spend through UPI, cards, shopping apps, food delivery, subscriptions, travel, and bills, but rarely understand where their money goes. This platform provides near real-time personal finance insights:

- Expense categorization
- Monthly income and expense dashboard
- Budget limit alerts
- Savings recommendations
- Future expense prediction
- Subscription tracking
- Unusual spending detection
- Bank/UPI/card CSV import
- Manual cash transaction entry
- Editable monthly budgets
- Searchable transaction history
- Account registration and login
- User-specific profile settings

## Architecture

```text
User CSV/PDF Statement or Manual Entry
        |
        v
Kafka Producer
        |
        v
Kafka Topic: transactions
        |
        v
Spark Structured Streaming
        |
        v
Cleaning + Categorization + Alert Flags
        |
        v
PostgreSQL
        |
        v
Streamlit Dashboard + Reports
```

## Tech Stack

| Part | Technology |
| --- | --- |
| Data ingestion | Kafka |
| Processing | Spark / PySpark |
| Storage | PostgreSQL |
| Analytics | Python, Pandas |
| Dashboard | Streamlit, Plotly |
| PDF import | pdfplumber, Tesseract OCR |
| Prediction | Scikit-learn |
| Deployment | Docker Compose |

## Project Structure

```text
.
├── app/
│   ├── dashboard.py
│   ├── db.py
│   └── transactions.py
├── config/
│   └── budgets.yml
├── data/
│   └── sample_transactions.csv
├── docker-compose.yml
├── requirements.txt
├── scripts/
│   ├── init_db.sql
│   ├── kafka_producer.py
│   ├── train_predictor.py
│   └── generate_sample_data.py
└── spark/
    ├── categorizer.py
    └── streaming_job.py
```

## Quick Start

1. Create a virtual environment and install dependencies:

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

2. On Windows PowerShell, load the project environment:

```powershell
.\scripts\setup_env.ps1
```

3. Start Kafka and PostgreSQL:

```bash
docker compose up -d
```

4. Load the database schema:

```bash
docker exec -i personal-financer-postgres psql -U finance_user -d personal_finance < scripts/init_db.sql
```

5. Optional: start the Kafka producer for a real user's exported CSV:

```bash
python scripts/kafka_producer.py --csv path/to/statement.csv --user "aarav" --loop
```

Optional: import a user CSV directly from the command line:

```bash
python scripts/load_csv_to_postgres.py --csv path/to/statement.csv --user "Aarav"
```

6. In another terminal, start Spark streaming:

```powershell
.\scripts\run_spark_streaming.ps1
```

7. Start the dashboard:

```bash
streamlit run app/dashboard.py
```

## Dashboard Output

The dashboard shows:

- Total monthly income
- Total monthly expense
- Category-wise expense pie chart
- Daily spending trend
- Top 5 spending categories
- Budget exceeded alerts
- Next month expense prediction
- Suspicious/unusual transaction alerts
- Recurring subscription candidates
- CSV import workflow
- Manual transaction entry
- Budget editor
- Searchable transaction table

## Real-World Usage Flow

1. Register an account with name, username, and password.
2. Log in to the Streamlit dashboard.
3. Go to **Profile Settings** and enter monthly income, savings target, currency, and unusual transaction threshold.
4. Go to the **Import** tab.
5. Upload a CSV/PDF statement or add manual transactions.
6. Review the detected transactions.
7. Save them into PostgreSQL for the logged-in account.
8. Use **Budgets** to set monthly category limits.
9. Use **Overview** for analytics and **Transactions** for search/review.

Budget recommendations are generated from the logged-in user's own expense transactions by calculating average monthly category spend and adding a small buffer. Users can edit the generated limits before saving.

The importer supports common columns such as:

- `date`, `transaction_date`, `value_date`
- `description`, `narration`, `merchant`, `remarks`
- `amount`
- or separate `debit` and `credit`
- `payment_mode`, `mode`, `channel`
- optional `transaction_id` / `reference`

PDF import supports text-based PDFs and scanned/image PDFs through Tesseract OCR. Scanned statements may still need manual review because OCR can misread merchant names or symbols.

## Interview Pitch

> My project is a Personal Finance Analytics Platform that processes transaction data in near real time using Kafka and Spark. It categorizes expenses, stores cleaned data in PostgreSQL, and displays spending insights through a dashboard. It also predicts future expenses and gives budget alerts to help users control spending.

## Extensions

- Add account-level separation for multiple bank accounts.
- Add authentication and encrypted storage.
- Add Gmail/SMS parsing for transaction messages.
- Add official bank account aggregation APIs where available.
- Add user authentication and multi-user budgets.
- Add Airflow for batch retraining.
- Deploy on cloud using managed Kafka, Databricks/EMR, and RDS.
- Add Power BI as an alternative dashboard layer.
