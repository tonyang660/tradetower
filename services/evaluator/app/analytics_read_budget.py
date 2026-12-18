"""Request-local statement budgets for DP1B analytics, without changing ingestion."""
from contextlib import contextmanager
from contextvars import ContextVar
from time import monotonic

_deadline: ContextVar[float | None] = ContextVar("strategy_read_deadline", default=None)

class AnalyticsBudgetExceeded(Exception):
    pass

@contextmanager
def strategy_read_budget(seconds: float = 22):
    token = _deadline.set(monotonic() + seconds)
    try:
        yield
    finally:
        _deadline.reset(token)

def prepare_analytics_read(cur, statement_cap_ms: int = 8000):
    deadline = _deadline.get()
    if deadline is None:
        return
    remaining = int((deadline - monotonic()) * 1000)
    if remaining <= 0:
        raise AnalyticsBudgetExceeded("strategy_request_budget_exhausted")
    # Connection is dedicated and autocommit; settings never apply to other
    # services/ingestion. set_config accepts a bound string parameter.
    cur.execute("SELECT set_config('statement_timeout', %s, false)", (str(min(remaining, statement_cap_ms)),))
