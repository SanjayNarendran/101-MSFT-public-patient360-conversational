"""The actions' clock.

now() is the real current time (America/New_York, naive, to the second). When CCC_NOW fixes "now" for a recording, the
clock starts there and keeps moving, so veto windows still count down and the simulated systems still answer.
"""
from __future__ import annotations

import datetime as dt
import os
import time

from ccc import db

_T0 = time.monotonic()


def now() -> dt.datetime:
    fixed = os.environ.get("CCC_NOW")
    if fixed:
        start = dt.datetime.fromisoformat(fixed).replace(tzinfo=None)
        return (start + dt.timedelta(seconds=time.monotonic() - _T0)).replace(microsecond=0)
    return db.now()


def ts(x) -> dt.datetime | None:
    """A naive timestamp from a datetime, a date or an ISO string (None stays None)."""
    if x is None or x == "":
        return None
    if isinstance(x, dt.datetime):
        return x.replace(tzinfo=None) if x.tzinfo is None else x.astimezone(db.TZ).replace(tzinfo=None)
    if isinstance(x, dt.date):
        return dt.datetime.combine(x, dt.time())
    s = str(x).strip()
    if len(s) == 10:
        return dt.datetime.combine(dt.date.fromisoformat(s), dt.time())
    return ts(dt.datetime.fromisoformat(s))


def day(x) -> dt.date | None:
    t = ts(x)
    return t.date() if t else None
