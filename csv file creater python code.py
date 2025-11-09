import pandas as pd
import yfinance as yf
import time
from datetime import datetime
import os
import numpy as np

# --- Configuration ---
INPUT_CSV_FILENAME = "MW-NIFTY500-LARGEMIDSMALL-EQUAL-CAP-WEIGHTED-06-Sep-2025.csv"
POLITE_DELAY = 0.5 # Increased delay for better API reliability

# --- Data Storage Initialization ---
catalog_data = []
market_data = []
symbols = []

# ==== Helper Functions ====

def fetch_ticker_info(symbol):
    """Tries to fetch ticker info using .NS suffix, and then without a suffix as a fallback."""
    clean_sym = symbol.upper().strip()

    # Ticker variations to try
    ticker_names = [
        f"{clean_sym}.NS",  # Standard NSE format
        clean_sym           # Sometimes the raw symbol works
    ]

    for ticker_name in ticker_names:
        try:
            ticker = yf.Ticker(ticker_name)
            info = ticker.info
            # We check for longName as a proxy for successful ticker lookup
            if info and info.get("longName"):
                return ticker_name, info
        except Exception:
            # Silently catch exceptions for this specific ticker name attempt
            pass

    return None, None

def safe_convert_to_float(value, is_int=False):
    """Safely converts a string value (potentially containing commas) to a float or int."""
    if pd.isna(value) or value is None:
        return None if not is_int else 0

    try:
        # 1. Convert to string and strip
        s = str(value).strip()

        # 2. Remove commas (e.g., "1,234.50" -> "1234.50")
        s = s.replace(',', '')

        # 3. Handle hyphens or non-numeric placeholder values
        if not s or not s.replace('.', '', 1).replace('-', '', 1).isdigit():
            return None if not is_int else 0

        # 4. Final conversion
        f_value = float(s)

        return int(f_value) if is_int else f_value
    except Exception:
        return None if not is_int else 0


# ==== 1. Load and Clean Input CSV ====
if not os.path.exists(INPUT_CSV_FILENAME):
    print(f"Error: Input file '{INPUT_CSV_FILENAME}' not found. Please ensure it is accessible.")
    exit()

try:
    # Read the CSV file
    df = pd.read_csv(INPUT_CSV_FILENAME)

    # Standardize column names (strip leading/trailing whitespace and remove newlines)
    df.columns = df.columns.str.replace(r'\s+', ' ', regex=True).str.strip()

    # Define standard column access names based on what is expected after cleaning
    SYMBOL_COL = 'SYMBOL'
    LTP_COL = 'LTP'
    OPEN_COL = 'OPEN'
    VOLUME_COL = 'VOLUME (shares)' # Assuming this is the standard volume column
    PCT_CHNG_COL = '%CHNG'

    # --- FIX: Filter out the index row which has spaces in its symbol name ---
    # Create a new DataFrame containing only actual stock symbols (no spaces in 'SYMBOL')
    df_stocks = df[~df[SYMBOL_COL].astype(str).str.contains(' ', na=False)].copy()

    # Reset the index of the filtered DataFrame for reliable row access later
    df_stocks.reset_index(drop=True, inplace=True)

    # Extract unique symbols from the filtered DataFrame
    symbols = df_stocks[SYMBOL_COL].astype(str).str.strip().unique().tolist()

    print(f"Loaded {len(df)} total rows from CSV.")
    print(f"Filtered to {len(df_stocks)} stock rows.")
    print(f"Found {len(symbols)} unique stock symbols to process.")

except Exception as e:
    print(f"Error loading or processing CSV file: {e}")
    exit()

# ==== 2. Data Extraction Loop ====
print("-" * 50)
print(f"Starting data extraction for {len(symbols)} symbols from Yahoo Finance...")

for index, sym in enumerate(symbols):
    # Use the robust fetch function to get metadata
    ticker_name_used, info = fetch_ticker_info(sym)

    if info is None:
        print(f"[{index + 1}/{len(symbols)}] Skipping {sym}: Metadata not found on Yahoo Finance after multiple attempts.")
        time.sleep(POLITE_DELAY)
        continue

    try:
        # Find the single corresponding row (snapshot) for the symbol in the cleaned DataFrame
        snap_df = df_stocks[df_stocks[SYMBOL_COL] == sym]

        if snap_df.empty:
            print(f"[{index + 1}/{len(symbols)}] Failed to find snapshot data for {sym} in CSV.")
            time.sleep(POLITE_DELAY)
            continue

        snap = snap_df.iloc[0]

        # --- CRITICAL: Safely extract and convert all required fields ---
        current_price = safe_convert_to_float(snap[LTP_COL])
        open_price = safe_convert_to_float(snap[OPEN_COL])
        percentage_change = safe_convert_to_float(snap[PCT_CHNG_COL])
        volume = safe_convert_to_float(snap[VOLUME_COL], is_int=True) # Volume should be integer

        if current_price is None or current_price <= 0:
             print(f"[{index + 1}/{len(symbols)}] Skipping {sym}: Price data unavailable/invalid from CSV.")
             time.sleep(POLITE_DELAY)
             continue

        # 1. Populate Stock Catalog Data (from yfinance metadata)
        catalog_data.append({
            "stock_symbol": sym,
            "company_name": info.get("longName", f"Company Name for {sym}"),
            "industry": info.get("industry", "N/A"),
            "exchange": "NSE" # Assumed based on the CSV
        })

        # 2. Populate Market Prices Data (from CSV snapshot)
        market_data.append({
            "stock_symbol": sym,
            "current_price": round(current_price, 4),
            "volume": volume,
            "open_price": round(open_price, 4) if open_price is not None else None,
            "percentage_change": round(percentage_change, 2) if percentage_change is not None else None,
            "last_updated": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        })

        print(f"[{index + 1}/{len(symbols)}] Done: {sym} (Ticker: {ticker_name_used})")

        # Polite delay
        time.sleep(POLITE_DELAY)

    except Exception as e:
        # Catch any remaining exception during data processing and log it
        print(f"[{index + 1}/{len(symbols)}] Failed to process data row for {sym}. Unexpected error: {e}")
        time.sleep(POLITE_DELAY)

# ==== 3. Dataframe Creation and CSV Output ====
print("-" * 50)

if catalog_data:
    # 1. Create and save the stock_catalog CSV
    catalog_df = pd.DataFrame(catalog_data)
    catalog_df.to_csv("stock_catalog.csv", index=False)
    print("✅ stock_catalog.csv generated successfully.")
else:
    print("⚠️ No data collected for stock_catalog.csv.")


if market_data:
    # 2. Create and save the market_prices CSV
    price_df = pd.DataFrame(market_data)
    price_df.to_csv("market_prices.csv", index=False)
    print("✅ market_prices.csv generated successfully.")
else:
     print("⚠️ No data collected for market_prices.csv.")

print("\nScript finished.")
