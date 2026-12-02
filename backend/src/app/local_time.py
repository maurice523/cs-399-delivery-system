"""The company's clock: US Eastern time, where every route runs.

Deadlines ("next business day, 5 PM"), "resolved today" and the times written
into case notes are Eastern. The US daylight-saving rule is coded here instead
of using zoneinfo, because the Cloudflare Worker (Pyodide) may not ship the
time zone database.
"""

from datetime import date, datetime, time, timedelta, timezone

EST = timezone(timedelta(hours=-5), "EST")
EDT = timezone(timedelta(hours=-4), "EDT")

PROMISE_HOUR = 17  # the default deadline: 5 PM on the next business day


def _sunday(year: int, month: int, nth: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(6 - first.weekday()) % 7, weeks=nth - 1)


def zone_at(moment: datetime) -> timezone:
    """EDT from the second Sunday of March (2 AM EST) to the first Sunday of November (2 AM EDT)."""
    utc = moment.astimezone(timezone.utc)
    starts = datetime.combine(_sunday(utc.year, 3, 2), time(7), timezone.utc)
    ends = datetime.combine(_sunday(utc.year, 11, 1), time(6), timezone.utc)
    return EDT if starts <= utc < ends else EST


def to_eastern(moment: datetime) -> datetime:
    return moment.astimezone(zone_at(moment))


def eastern(day: date, hour: int, minute: int = 0) -> datetime:
    """That wall-clock time in Eastern, as an aware datetime (fine for any hour but 1-3 AM on a switch day)."""
    guess = datetime.combine(day, time(hour, minute), EST)
    return datetime.combine(day, time(hour, minute), zone_at(guess))


def start_of_today(now: datetime) -> datetime:
    """Midnight Eastern at the start of `now`'s day."""
    return eastern(to_eastern(now).date(), 0)


def next_business_day_deadline(now: datetime) -> datetime:
    """5 PM Eastern on the next weekday after `now` (holidays are not modelled)."""
    day = to_eastern(now).date() + timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return eastern(day, PROMISE_HOUR)


def clock(moment: datetime) -> str:
    """'3:42 PM' in Eastern. Built by hand: strftime's %-I is not portable."""
    local = to_eastern(moment)
    hour = local.hour % 12 or 12
    return f"{hour}:{local.minute:02d} {'AM' if local.hour < 12 else 'PM'}"


def stamp(moment: datetime) -> str:
    """'Dec 1, 3:42 PM' in Eastern."""
    local = to_eastern(moment)
    return f"{local:%b} {local.day}, {clock(moment)}"


def parse_iso(value: str) -> datetime:
    """Our stored timestamps ("2026-12-01T15:04:05Z") as aware datetimes."""
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def duration(minutes: float) -> str:
    """A short duration: '52m', '1h 40m', '2d 3h'."""
    minutes = int(abs(minutes))
    days, rest = divmod(minutes, 24 * 60)
    hours, mins = divmod(rest, 60)
    if days:
        return f"{days}d {hours}h" if hours else f"{days}d"
    if hours:
        return f"{hours}h {mins}m" if mins else f"{hours}h"
    return f"{mins}m"
