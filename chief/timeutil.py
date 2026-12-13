"""Time, done one way everywhere.

Every window in the challenge is half-open: start inclusive, end exclusive. `visible` is the only
place that rule is written.
"""
from datetime import datetime

from . import config


def parse(value):
    """ISO-8601 string -> timezone-aware datetime. None stays None.

    Python 3.9's fromisoformat does not accept a trailing 'Z', so it is normalised. Naive
    timestamps are rejected: comparing them with aware ones would be meaningless.
    """
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError("timestamp must be a string, got %r" % (value,))
    text = value.strip()
    if text[-1:] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("timestamp has no UTC offset: %r" % (value,))
    return moment


def visible(start, end, t):
    """start <= t < end, where end None means open-ended."""
    return start <= t and (end is None or t < end)


def _offset(moment):
    minutes = int(moment.utcoffset().total_seconds() // 60)
    sign = "+" if minutes >= 0 else "-"
    minutes = abs(minutes)
    return "%s%02d:%02d" % (sign, minutes // 60, minutes % 60)


def local(moment):
    return moment.astimezone(config.SERVICE_TZ)


def ist_minute(moment):
    """GUIDE: output times in India time to the minute, as YYYY-MM-DDTHH:MM+05:30."""
    m = local(moment)
    return m.strftime("%Y-%m-%dT%H:%M") + _offset(m)


def clock(moment):
    """HH:MM in India time, for sentences."""
    return local(moment).strftime("%H:%M")


def service_day(t):
    """The day whose passes and dispatch apply to a question asked at t."""
    if config.SERVICE_DAY:
        return config.SERVICE_DAY
    return local(t).date().isoformat()
