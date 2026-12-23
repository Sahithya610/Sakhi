"""Calendar context is request-local. Never derive identity or the clock from it."""
from contextvars import ContextVar
from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_ZONE = "Asia/Kolkata"
device_zone = ContextVar("device_zone", default=DEFAULT_ZONE)


def zone_for(name: str) -> ZoneInfo:
    if (not name or len(name) > 128 or not name.isascii()
            or name in {"localtime", "posixrules"} or name.startswith(("posix/", "right/"))):
        raise ValueError("Invalid IANA timezone")
    try:
        return ZoneInfo(name)
    except (ValueError, ZoneInfoNotFoundError, OSError):
        raise ValueError("Invalid IANA timezone") from None


def end_of_day(day: date, name: str) -> datetime:
    zone = zone_for(name)
    try:
        # Choose the later instant if the very end of this date is repeated.
        bound = datetime.combine(day, time.max, zone).replace(fold=1).astimezone(UTC)
        local = bound.astimezone(zone)
        if local.date() == day and local.time() == time.max:
            return bound
    except OverflowError:
        pass
    raise ValueError("Date has no representable end in this timezone")


def upper_bound(value: date, name: str) -> datetime:
    if isinstance(value, datetime):
        if value.utcoffset() is None:
            raise ValueError("An explicit UTC offset is required")
        try:
            return value.astimezone(UTC)
        except OverflowError as exc:
            raise ValueError("Timestamp is outside the supported UTC range") from exc
    return end_of_day(value, name)


def reference_time() -> tuple[str, datetime]:
    """Capture before dispatching extraction, including for deferred work."""
    return device_zone.get(), datetime.now(UTC)
