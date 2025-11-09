import os
from pathlib import Path
import mysql.connector
try:
    from dotenv import load_dotenv
    # Load .env from project folder if present
    env_path = Path(__file__).resolve().parent / ".env"
    if env_path.exists():
        load_dotenv(env_path)
except Exception:
    # dotenv is optional; ignore if not installed
    pass

# Update these values to match your local MySQL setup
MYSQL_HOST = os.environ.get("MYSQL_HOST", "localhost")
# Use a dedicated app user by default; override via env vars or .env
MYSQL_USER = os.environ.get("MYSQL_USER", "portfolio_user")
MYSQL_PASSWORD = os.environ.get("MYSQL_PASSWORD", "Portfolio#2025")
# Database from your SQL: note it contains spaces
MYSQL_DATABASE = os.environ.get("MYSQL_DATABASE", "Stock Portfolio Management")


def get_connection():
    """Return a new MySQL connection to the target database.
    The DB name has spaces; mysql-connector handles this fine as the default DB,
    so we avoid qualifying tables with the DB name in queries.
    """
    return mysql.connector.connect(
        host=MYSQL_HOST,
        user=MYSQL_USER,
        password=MYSQL_PASSWORD,
        database=MYSQL_DATABASE,
        autocommit=False,
    )
