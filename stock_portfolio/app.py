import uuid
from datetime import datetime
from decimal import Decimal
from typing import Optional

from fastapi import FastAPI, Request, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

try:
    # When executed from project root with package context
    from db import get_connection  # type: ignore
except ModuleNotFoundError:
    # Fallback if run as part of the package (e.g. uvicorn stock_portfolio.app:app)
    from .db import get_connection  # type: ignore
import os

app = FastAPI()
app.add_middleware(SessionMiddleware, secret_key="change-this-session-secret")

# Static and templates
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

# --------- Background market updater startup ---------

@app.on_event("startup")
def _start_market_updater():
    """Start the market updater in a background thread when the app starts.
    Import is done lazily to avoid packaging/import mode issues.
    """
    try:
        try:
            from stock_portfolio.market_updater import start_background_updater  # type: ignore
        except Exception:
            # Fallback if running as a plain module (no package prefix)
            from market_updater import start_background_updater  # type: ignore
        start_background_updater()
        print("[startup] Background market updater started")
    except Exception as e:
        # Don't crash the app if updater can't start; log the reason instead
        print(f"[startup] Market updater not started: {e}")


# --------- Helpers ---------

def _uuid() -> str:
    return uuid.uuid4().hex


def require_login(request: Request) -> Optional[str]:
    user_id = request.session.get("user_id")
    return user_id


# --------- Routes ---------

@app.get("/", response_class=HTMLResponse)
async def login_page(request: Request):
    # If already logged in, go to dashboard
    if request.session.get("user_id"):
        return RedirectResponse(url="/dashboard", status_code=302)
    # Optional success message after registration
    success = request.query_params.get("registered") == "1"
    return templates.TemplateResponse(
        "login.html", {"request": request, "error": None, "success": success}
    )


@app.post("/login")
async def login(request: Request, username: str = Form(...), password: str = Form(...)):
    try:
        with get_connection() as conn:
            cur = conn.cursor(dictionary=True)
            cur.execute(
                "SELECT * FROM login_credentials WHERE username=%s AND password_hash=%s",
                (username, password),
            )
            cred = cur.fetchone()
            if not cred:
                return templates.TemplateResponse(
                    "login.html",
                    {"request": request, "error": "Invalid username or password", "success": False},
                    status_code=400,
                )
            # Fetch user profile record
            cur.execute("SELECT * FROM users WHERE login_ref=%s", (cred["login_id"],))
            user = cur.fetchone()
            if not user:
                # Strict behavior: no implicit creation here; the user must register first
                return templates.TemplateResponse(
                    "login.html",
                    {"request": request, "error": "Account exists without profile. Please register again.", "success": False},
                    status_code=400,
                )
            user_id = user["user_id"]
            # Update last_login
            cur.execute(
                "UPDATE login_credentials SET last_login=%s WHERE login_id=%s",
                (datetime.now(), cred["login_id"]),
            )
            conn.commit()
    except Exception as e:
        # Graceful error on DB/connect issues
        return templates.TemplateResponse(
            "login.html",
            {"request": request, "error": f"Login failed: {str(e)}", "success": False},
            status_code=500,
        )

    request.session["login_id"] = cred["login_id"]
    request.session["user_id"] = user_id
    return RedirectResponse(url="/dashboard", status_code=302)


@app.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse(url="/", status_code=302)


@app.get("/register", response_class=HTMLResponse)
async def register_page(request: Request):
    return templates.TemplateResponse("register.html", {"request": request, "error": None})


@app.post("/register")
async def register(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    dob: str = Form(...),
    first_name: str = Form(...),
    last_name: str = Form(...),
    contact_number: str = Form("")
):
    login_id = _uuid()
    user_id = _uuid()

    # Validate/normalize DOB to YYYY-MM-DD
    try:
        dob_dt = datetime.strptime(dob, "%Y-%m-%d").date()
    except ValueError:
        return templates.TemplateResponse(
            "register.html",
            {"request": request, "error": "Invalid date format. Please use YYYY-MM-DD."},
            status_code=400,
        )

    try:
        with get_connection() as conn:
            cur = conn.cursor(dictionary=True)
            # Check username uniqueness
            cur.execute("SELECT 1 FROM login_credentials WHERE username=%s", (username,))
            if cur.fetchone():
                return templates.TemplateResponse(
                    "register.html",
                    {"request": request, "error": "Username already exists"},
                    status_code=400,
                )
            # Create login + user
            cur.execute(
                """
                INSERT INTO login_credentials (login_id, username, password_hash, dob, last_login)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (login_id, username, password, dob_dt, None),
            )
            cur.execute(
                """
                INSERT INTO users (user_id, login_ref, first_name, last_name, contact_number, wallet)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (user_id, login_id, first_name, last_name, contact_number or None, Decimal("100000.00")),
            )
            conn.commit()
    except Exception as e:
        return templates.TemplateResponse(
            "register.html",
            {"request": request, "error": f"Registration failed: {str(e)}"},
            status_code=500,
        )

    # After register, redirect to login page with success flag
    return RedirectResponse(url="/?registered=1", status_code=303)


@app.get("/health", response_class=HTMLResponse)
async def health(request: Request):
    """Simple DB connectivity check to help diagnose 500s."""
    try:
        with get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT CURRENT_USER(), DATABASE()")
            row = cur.fetchone()
        return HTMLResponse(content=f"OK: DB reachable as {row[0]} on {row[1]}")
    except Exception as e:
        return HTMLResponse(content=f"ERROR: {e}", status_code=500)


@app.post("/setup-db-user")
async def setup_db_user(request: Request):
    """Attempt to create the application DB user using root credentials from environment/.env.
    This is safe to call locally; it won't run unless MYSQL_ROOT_PASSWORD is provided.
    """
    mysql_host = os.environ.get("MYSQL_HOST", "localhost")
    mysql_db = os.environ.get("MYSQL_DATABASE", "Stock Portfolio Management")
    app_user = os.environ.get("MYSQL_USER", "portfolio_user")
    app_pass = os.environ.get("MYSQL_PASSWORD", "Portfolio#2025")
    root_user = os.environ.get("MYSQL_ROOT_USER", "root")
    root_pass = os.environ.get("MYSQL_ROOT_PASSWORD")
    if not root_pass:
        raise HTTPException(status_code=400, detail="MYSQL_ROOT_PASSWORD is not set")

    try:
        import mysql.connector
        root_conn = mysql.connector.connect(host=mysql_host, user=root_user, password=root_pass)
        root_conn.autocommit = True
        cur = root_conn.cursor()
        cur.execute(f"CREATE DATABASE IF NOT EXISTS `{mysql_db}`;")
        cur.execute(
            f"CREATE USER IF NOT EXISTS '{app_user}'@'localhost' IDENTIFIED BY %s;",
            (app_pass,),
        )
        cur.execute(f"GRANT ALL PRIVILEGES ON `{mysql_db}`.* TO '{app_user}'@'localhost';")
        cur.execute("FLUSH PRIVILEGES;")
        cur.close()
        root_conn.close()
        return {"status": "ok", "message": f"User {app_user} ensured and granted on {mysql_db}"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request):
    user_id = require_login(request)
    if not user_id:
        return RedirectResponse(url="/", status_code=302)

    with get_connection() as conn:
        cur = conn.cursor(dictionary=True)
        cur.execute("SELECT * FROM users WHERE user_id=%s", (user_id,))
        user = cur.fetchone()
        cur.execute(
            "SELECT * FROM user_portfolio WHERE user_id=%s ORDER BY creation_date DESC",
            (user_id,),
        )
        portfolios = cur.fetchall()

    return templates.TemplateResponse(
        "dashboard.html",
        {"request": request, "user": user, "portfolios": portfolios},
    )


@app.post("/create_portfolio")
async def create_portfolio(request: Request, portfolio_name: str = Form(...)):
    user_id = require_login(request)
    if not user_id:
        return RedirectResponse(url="/", status_code=302)

    pid = _uuid()
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO user_portfolio (portfolio_id, user_id, portfolio_name, pamount) VALUES (%s, %s, %s, %s)",
            (pid, user_id, portfolio_name, Decimal("0.00")),
        )
        conn.commit()
    return RedirectResponse(url="/dashboard", status_code=302)


@app.get("/portfolio", response_class=HTMLResponse)
async def portfolio_page(request: Request, portfolio_id: str):
    user_id = require_login(request)
    if not user_id:
        return RedirectResponse(url="/", status_code=302)

    with get_connection() as conn:
        cur = conn.cursor(dictionary=True)
        # Validate portfolio ownership
        cur.execute(
            "SELECT * FROM user_portfolio WHERE portfolio_id=%s AND user_id=%s",
            (portfolio_id, user_id),
        )
        portfolio = cur.fetchone()
        if not portfolio:
            return RedirectResponse(url="/dashboard", status_code=302)

        # Holdings joined with live prices
        cur.execute(
            """
            SELECT h.holding_id, h.stock_symbol, h.quantity, h.average_cost,
                   mp.current_price, mp.open_price, mp.percent_change, mp.last_updated
            FROM user_holdings h
            LEFT JOIN market_prices mp ON mp.stock_symbol = h.stock_symbol
            WHERE h.user_id=%s AND h.portfolio_id=%s
            ORDER BY h.stock_symbol
            """,
            (user_id, portfolio_id),
        )
        holdings = cur.fetchall()

        # User info for wallet
        cur.execute("SELECT * FROM users WHERE user_id=%s", (user_id,))
        user = cur.fetchone()

        # Recent transactions (user-wide)
        cur.execute(
            "SELECT * FROM user_transactions WHERE user_id=%s ORDER BY execution_date DESC LIMIT 50",
            (user_id,),
        )
        txns = cur.fetchall()

    # Compute totals
    total_value = Decimal("0")
    for row in holdings:
        if row.get("current_price") is not None:
            total_value += Decimal(row["current_price"]) * Decimal(row["quantity"])

    return templates.TemplateResponse(
        "portfolio.html",
        {
            "request": request,
            "portfolio": portfolio,
            "holdings": holdings,
            "transactions": txns,
            "user": user,
            "total_value": total_value,
        },
    )


@app.get("/trade", response_class=HTMLResponse)
async def trade_page(request: Request, portfolio_id: Optional[str] = None):
    user_id = require_login(request)
    if not user_id:
        return RedirectResponse(url="/", status_code=302)

    with get_connection() as conn:
        cur = conn.cursor(dictionary=True)
        cur.execute("SELECT * FROM users WHERE user_id=%s", (user_id,))
        user = cur.fetchone()

        cur.execute("SELECT * FROM market_prices ORDER BY stock_symbol")
        market = cur.fetchall()

        cur.execute(
            "SELECT portfolio_id, portfolio_name FROM user_portfolio WHERE user_id=%s ORDER BY creation_date DESC",
            (user_id,),
        )
        portfolios = cur.fetchall()

    # Default to first portfolio if not provided
    if not portfolio_id and portfolios:
        portfolio_id = portfolios[0]["portfolio_id"]

    return templates.TemplateResponse(
        "trade.html",
        {
            "request": request,
            "user": user,
            "market": market,
            "portfolios": portfolios,
            "portfolio_id": portfolio_id,
        },
    )


@app.post("/buy")
async def buy(request: Request, portfolio_id: str = Form(...), stock_symbol: str = Form(...), quantity: int = Form(...)):
    user_id = require_login(request)
    if not user_id:
        return RedirectResponse(url="/", status_code=302)
    qty = int(quantity)
    if qty <= 0:
        return RedirectResponse(url=f"/trade?portfolio_id={portfolio_id}", status_code=302)

    with get_connection() as conn:
        try:
            cur = conn.cursor(dictionary=True)
            # Validate portfolio
            cur.execute(
                "SELECT 1 FROM user_portfolio WHERE portfolio_id=%s AND user_id=%s",
                (portfolio_id, user_id),
            )
            if not cur.fetchone():
                return RedirectResponse(url="/dashboard", status_code=302)

            # Get price
            cur.execute(
                "SELECT current_price FROM market_prices WHERE stock_symbol=%s",
                (stock_symbol,),
            )
            row = cur.fetchone()
            if not row or row["current_price"] is None:
                return RedirectResponse(url=f"/trade?portfolio_id={portfolio_id}", status_code=302)
            price = Decimal(str(row["current_price"]))
            cost = price * qty

            # Wallet check
            cur.execute("SELECT wallet FROM users WHERE user_id=%s FOR UPDATE", (user_id,))
            user = cur.fetchone()
            wallet = Decimal(str(user["wallet"]))
            if wallet < cost:
                return RedirectResponse(url=f"/trade?portfolio_id={portfolio_id}", status_code=302)

            # Upsert holding
            cur.execute(
                "SELECT holding_id, quantity, average_cost FROM user_holdings WHERE user_id=%s AND portfolio_id=%s AND stock_symbol=%s FOR UPDATE",
                (user_id, portfolio_id, stock_symbol),
            )
            h = cur.fetchone()
            if not h:
                cur2 = conn.cursor()
                cur2.execute(
                    """
                    INSERT INTO user_holdings (holding_id, user_id, portfolio_id, stock_symbol, quantity, average_cost)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (_uuid(), user_id, portfolio_id, stock_symbol, qty, price),
                )
            else:
                new_qty = int(h["quantity"]) + qty
                new_avg = (
                    Decimal(str(h["average_cost"])) * Decimal(h["quantity"]) + price * qty
                ) / Decimal(new_qty)
                cur2 = conn.cursor()
                cur2.execute(
                    "UPDATE user_holdings SET quantity=%s, average_cost=%s WHERE holding_id=%s",
                    (new_qty, new_avg, h["holding_id"]),
                )

            # Deduct wallet
            cur2 = conn.cursor()
            cur2.execute("UPDATE users SET wallet=wallet-%s WHERE user_id=%s", (cost, user_id))

            # Transaction record
            cur2.execute(
                """
                INSERT INTO user_transactions (transaction_id, user_id, stock_symbol, transaction_type, quantity, execution_price)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (_uuid(), user_id, stock_symbol, "BUY", qty, price),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    return RedirectResponse(url=f"/portfolio?portfolio_id={portfolio_id}", status_code=302)


@app.post("/sell")
async def sell(request: Request, portfolio_id: str = Form(...), stock_symbol: str = Form(...), quantity: int = Form(...)):
    user_id = require_login(request)
    if not user_id:
        return RedirectResponse(url="/", status_code=302)
    qty = int(quantity)
    if qty <= 0:
        return RedirectResponse(url=f"/portfolio?portfolio_id={portfolio_id}", status_code=302)

    with get_connection() as conn:
        try:
            cur = conn.cursor(dictionary=True)
            # Validate holding
            cur.execute(
                "SELECT holding_id, quantity, average_cost FROM user_holdings WHERE user_id=%s AND portfolio_id=%s AND stock_symbol=%s FOR UPDATE",
                (user_id, portfolio_id, stock_symbol),
            )
            h = cur.fetchone()
            if not h or int(h["quantity"]) < qty:
                return RedirectResponse(url=f"/portfolio?portfolio_id={portfolio_id}", status_code=302)

            # Get price
            cur.execute(
                "SELECT current_price FROM market_prices WHERE stock_symbol=%s",
                (stock_symbol,),
            )
            row = cur.fetchone()
            if not row or row["current_price"] is None:
                return RedirectResponse(url=f"/portfolio?portfolio_id={portfolio_id}", status_code=302)
            price = Decimal(str(row["current_price"]))
            proceeds = price * qty

            # Update or delete holding
            remaining = int(h["quantity"]) - qty
            cur2 = conn.cursor()
            if remaining == 0:
                cur2.execute("DELETE FROM user_holdings WHERE holding_id=%s", (h["holding_id"],))
            else:
                cur2.execute(
                    "UPDATE user_holdings SET quantity=%s WHERE holding_id=%s",
                    (remaining, h["holding_id"]),
                )

            # Credit wallet
            cur2.execute("UPDATE users SET wallet=wallet+%s WHERE user_id=%s", (proceeds, user_id))

            # Transaction record
            cur2.execute(
                """
                INSERT INTO user_transactions (transaction_id, user_id, stock_symbol, transaction_type, quantity, execution_price)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (_uuid(), user_id, stock_symbol, "SELL", qty, price),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    return RedirectResponse(url=f"/portfolio?portfolio_id={portfolio_id}", status_code=302)
