import psycopg
from analytics_read_budget import read_timeout_ms

from config import (
    POSTGRES_HOST,
    POSTGRES_PORT,
    POSTGRES_DB,
    POSTGRES_USER,
    POSTGRES_PASSWORD,
)


def get_conn():
    timeout = read_timeout_ms()
    # Request-local settings; ingestion uses the original connection contract.
    read_options = {} if timeout is None else {
        "connect_timeout": 3,
        "options": f"-c statement_timeout={timeout} -c lock_timeout=2000 -c default_transaction_read_only=on",
    }
    return psycopg.connect(
        host=POSTGRES_HOST,
        port=POSTGRES_PORT,
        dbname=POSTGRES_DB,
        user=POSTGRES_USER,
        password=POSTGRES_PASSWORD,
        autocommit=True,
        **read_options,
    )

