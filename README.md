# Stock Portfolio Management

Small FastAPI app for a practice stock portfolio backed by MySQL. You can register, create portfolios, buy/sell simulated holdings, and see live price updates pulled from `yfinance`.

Below: what’s here, how the database is structured, where code lives, how transactions/concurrency are handled, and how to run it.


## Overview

Features:

- User registration & login
- Multiple named portfolios per user
- Holdings + transaction ledger (BUY / SELL)
- Background price updater (yfinance) writing into `market_prices`
- FastAPI + Jinja2 templates UI

Goal: a compact demo of DB concepts (transactions, row locks, foreign keys, triggers, stored procs, upserts).

---

## Architecture

- Web app: FastAPI (`stock_portfolio/app.py`)
- DB access: `mysql-connector-python` (`stock_portfolio/db.py`)
- Market feed: `yfinance` (`stock_portfolio/market_updater.py`)
- Schema: `project_script.sql` (root). Extras (triggers/procs): `stock_portfolio/dbms_extras.sql`.

Pattern: classic server-rendered pages + form posts. Routes execute SQL directly (kept explicit for learning, not abstracted behind an ORM).

---

## Schema

Authoritative script: `project_script.sql` (root). Optional: `stock_portfolio/dbms_extras.sql` for triggers/procs.

Tables:

- `stock_catalog` (stock_symbol PK) — master list of symbols available for trading.
- `market_prices` (stock_symbol PK) — latest market snapshot per symbol.
- `login_credentials` — authentication records.
- `users` — user profiles and wallet balances.
- `user_portfolio` — named portfolios per user.
- `user_holdings` — each user's holdings per portfolio (unique on user+portfolio+symbol).
- `user_transactions` — ledger of executed buys and sells.

CSV bulk import: If `LOAD DATA LOCAL INFILE` statements reference `E:/Project/DBMS/files/`, either supply those CSVs or delete/edit those lines.

---

## DB fundamentals in use

- Transactions: connections default to `autocommit=False`; buy/sell logic wraps changes then commits or rolls back.
- Row locks: `SELECT ... FOR UPDATE` on wallet and holdings prevents race conditions under concurrent trades.
- Integrity: foreign keys + `CHECK` constraints (e.g. wallet non-negative).
- Upserts: market prices use `INSERT ... ON DUPLICATE KEY UPDATE` for atomic refresh.

---

## Triggers & stored procedures (optional)

In `stock_portfolio/dbms_extras.sql`:
- Trigger `prevent_negative_wallet`: stops wallet from dropping below zero.
- Procs `sp_buy_stock`, `sp_sell_stock`: DB-side implementations of trading with locks + error signaling.

Use them if you want logic enforced in the database layer instead of the app.

---

## Live market updater

`stock_portfolio/market_updater.py`:
1. Reads `stock_catalog` for symbols.
2. Pulls prices from `yfinance` (tries `SYM.NS`, then `SYM`).
3. Upserts into `market_prices`.

It auto-starts on app startup and runs continuously without deliberate sleeps. Add a delay later if you hit API rate limits.

---

## Workflow

1. Provision the database
  - Run `project_script.sql` (at the repo root) as a MySQL privileged user (root) to create the database and tables.
  - If your script includes `LOAD DATA LOCAL INFILE` lines and you have the CSV files, those will bulk-load tables automatically (ensure `local_infile` is enabled on the server).

2. Create application DB user (recommended)
  - Use the app endpoint `POST /setup-db-user` with root creds set in your environment or `.env`.

3. Configure the application
   - Copy `stock_portfolio/.env.example` to `stock_portfolio/.env` and set `MYSQL_HOST`, `MYSQL_USER`, `MYSQL_PASSWORD`, `MYSQL_DATABASE` as needed. `db.py` will load these values automatically if present.

4. Start the web server
  - Activate your virtual environment and run `uvicorn app:app` from the `stock_portfolio/` directory (so `static/` and `templates/` resolve correctly).
  - Register a new account via `/register` and log in via `/`.

5. Populate `stock_catalog` (if not loaded via CSV)
   - Insert rows manually into `stock_catalog` or use the CSV generator script included elsewhere in the repo.

6. Market updater
  - No manual step needed. The updater starts automatically on app startup and continuously updates `market_prices`.

7. Trade
  - Use the Trade page: reads live prices, locks wallet + holding rows, updates, logs transaction, commits.

---

## Request flow quick map

- Register: POST `/register` → create login + user rows.
- Login: POST `/login` → verify credentials, load user.
- Create portfolio: POST `/create_portfolio`.
- View portfolio: GET `/portfolio` joins holdings + market prices.
- Trade: POST `/buy` / `/sell` → transactional update.
- Market list: GET `/trade` shows prices.
- Health: GET `/health`.
- DB user provisioning: POST `/setup-db-user`.

---

## File map

- `project_script.sql` — schema.
- `stock_portfolio/dbms_extras.sql` — optional trigger & procs.
- `stock_portfolio/app.py` — FastAPI routes + trading logic.
- `stock_portfolio/db.py` — connection helper (loads env vars).
- `stock_portfolio/market_updater.py` — continuous price updater.
- `stock_portfolio/templates/` — Jinja2 HTML.
- `stock_portfolio/static/` — CSS/JS.
- `RUN_STEPS.txt` — short Windows setup steps.

---

## Quick start

```powershell
cd E:\Project\DBMS\pro
py -3 -m venv .venv
\.\.venv\Scripts\Activate.ps1
pip install -r .\requirements.txt
cd stock_portfolio
mysql -u root -p < ..\project_script.sql
# (optionally) mysql -u root -p < .\dbms_extras.sql
uvicorn app:app
```

---

## Troubleshooting

- Access denied (1045): ensure correct MySQL user/host creds; use `/setup-db-user` with root vars if needed.
- CSV load errors: remove or fix `LOAD DATA` lines pointing to missing paths.
- PowerShell execution policy: run python directly if activation is blocked.
- Passwords: plaintext here for simplicity; swap to hashing (bcrypt/argon2) + HTTPS in any real deployment.


