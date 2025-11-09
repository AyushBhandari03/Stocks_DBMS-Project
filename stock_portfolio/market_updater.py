"""Market updater: continuously fetch prices and upsert into market_prices.

Minimal, app-friendly module:
- update_all_once(): run one batch (fetch & upsert all symbols)
- run_continuous(): run batches back-to-back until process exit (no sleeps)
- start_background_updater(): start a daemon thread to run continuously

Intended usage from FastAPI app startup:
    from stock_portfolio.market_updater import start_background_updater
    @app.on_event("startup")
    def _start():
        start_background_updater()
"""

from datetime import datetime
import threading

try:
    import yfinance as yf
except Exception:
    yf = None

try:
    from .db import get_connection
except Exception:
    from db import get_connection


def _log(msg: str):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{now}] {msg}")


def get_symbols():
    try:
        with get_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT stock_symbol FROM stock_catalog")
            return [row[0] for row in cur.fetchall()]
    except Exception as e:
        _log(f"ERROR getting symbols from DB: {e}")
        return []


def fetch_price(sym: str):
    if yf is None:
        raise RuntimeError("yfinance not available; install with `pip install yfinance`")

    candidates = [f"{sym}.NS", sym]
    for tkr in candidates:
        try:
            t = yf.Ticker(tkr)
            fi = getattr(t, "fast_info", None)
            last = None
            openp = None
            vol = None
            if fi:
                last = fi.get("last_price") or fi.get("lastPrice")
                openp = fi.get("open")
                vol = fi.get("last_volume") or fi.get("volume")
            if last is None or openp is None:
                hist = t.history(period="1d")
                if not hist.empty:
                    last = float(hist["Close"].iloc[-1])
                    openp = float(hist["Open"].iloc[0])
                    try:
                        vol = int(hist["Volume"].iloc[-1])
                    except Exception:
                        vol = None
            if last is not None and openp is not None:
                pct = ((float(last) - float(openp)) / float(openp)) * 100 if float(openp) != 0 else 0.0
                return float(last), float(openp), float(pct), int(vol) if vol is not None else None
        except Exception:
            continue
    return None, None, None, None


def upsert_price(sym: str, last: float, openp: float, pct: float, vol):
    try:
        with get_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO market_prices (stock_symbol, current_price, open_price, percent_change, volume)
                VALUES (%s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                  current_price=VALUES(current_price),
                  open_price=VALUES(open_price),
                  percent_change=VALUES(percent_change),
                  volume=VALUES(volume),
                  last_updated=CURRENT_TIMESTAMP
                """,
                (sym, last, openp, pct, vol),
            )
            conn.commit()
    except Exception as e:
        _log(f"ERROR upserting {sym}: {e}")


def update_all_once() -> int:
    syms = get_symbols()
    if not syms:
        return 0
    updated = 0
    for sym in syms:
        try:
            last, openp, pct, vol = fetch_price(sym)
            if last is None:
                continue
            upsert_price(sym, last, openp, pct, vol)
            updated += 1
        except Exception as e:
            _log(f"ERROR processing {sym}: {e}")
            continue
    return updated


def run_continuous():
    _log("Market updater started (continuous, no delay)")
    try:
        while True:
            update_all_once()
    except KeyboardInterrupt:
        _log("Market updater stopped")


_bg_thread: threading.Thread | None = None


def start_background_updater() -> threading.Thread:
    global _bg_thread
    if _bg_thread and _bg_thread.is_alive():
        return _bg_thread
    _bg_thread = threading.Thread(target=run_continuous, name="market-updater", daemon=True)
    _bg_thread.start()
    _log("Background market updater thread started")
    return _bg_thread


if __name__ == "__main__":
    run_continuous()
