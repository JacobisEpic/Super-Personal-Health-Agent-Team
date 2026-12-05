"""The application clock.

Every timestamp in the app comes from `real_now()`. Demo time is the real clock plus a persisted offset (see
`store.now`), so it keeps running and can still be advanced. Production reads the system clock; tests and evaluations
install a fixed source with `use()`. The host clock is never changed.
"""
from datetime import UTC, datetime, timedelta

from zoneinfo import ZoneInfo

TIMEZONE = "America/New_York"
ZONE = ZoneInfo(TIMEZONE)


def system():
    return datetime.now(UTC)


_source = system


class Fixed:
    """A deterministic source for tests. `advance()` moves it forward like real time passing."""

    def __init__(self, at):
        self.at = datetime.fromisoformat(at) if isinstance(at, str) else at

    def __call__(self):
        return self.at

    def advance(self, **delta):
        self.at += timedelta(**delta)
        return self.at


def use(source=None):
    """Install a clock source (a callable returning an aware datetime, or a datetime/ISO string to freeze at).
    Returns the previous source so callers can restore it. `None` restores the system clock."""
    global _source
    previous = _source
    _source = Fixed(source) if isinstance(source, (str, datetime)) else (source or system)
    return previous


def real_now():
    value = _source()
    if value.tzinfo is None:
        raise ValueError("Clock sources must return timezone-aware datetimes")
    return value.astimezone(UTC)


def local(value):
    return (datetime.fromisoformat(value) if isinstance(value, str) else value).astimezone(ZONE)
