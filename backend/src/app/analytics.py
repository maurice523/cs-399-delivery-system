"""Exception analytics (FR-6): the manager's dashboard numbers, and the case lists behind them.

    await summary(db, days, now)        # everything the dashboard shows, in one response
    await case_list(db, filters, now)   # the cases behind any number (the drill-down)

Read-only. Nothing here writes, so the delay rule (which runs on every queue
read) is not run either: a delay that no queue read has noticed yet isn't counted.

Definitions
- Range: the last `days` calendar days in US Eastern (app/local_time.py), today
  included: from midnight Eastern `days - 1` days ago up to now.
- A case is in the range when it was detected in it (exceptions.detected_at).
- A delivery is an order. It is in the range when it was placed in it (orders.created_at).
- rate_per_100 = cases in the range / deliveries in the range, for the same group, x 100.
  The two are counted separately, so a case on an order placed just before the
  range counts on top only. Every rate ships with both counts, and with
  small_sample when it rests on fewer than SMALL_SAMPLE deliveries.
- "Now" numbers (open, aging, open over 8h) ignore the range; "today" starts at
  midnight Eastern, like the queue's Resolved today.
- Carrier: an order with no route (straight from the store) is carried by the
  company fleet, as dispatch treats it (repo.FLEET_ORDER).
- Weekday and time of day: Eastern, of detected_at for cases and created_at for deliveries.

Every group, bar and tile carries `filter`: the query parameters of
GET /api/analytics/cases that list exactly the cases it counts. A missing
route, state or customer segment is the value "none".
"""

import statistics
from datetime import datetime, timedelta

from app import repo
from app.db import Database, to_iso
from app.exceptions import queue
from app.exceptions.constants import OUTCOME_LABELS, OUTCOMES, SEGMENT_LABELS, SEGMENTS, TYPE_LABELS, TYPES
from app.local_time import eastern, parse_iso, start_of_today, to_eastern, zone_at

DAYS_CHOICES = (7, 30)
MAX_LIST_DAYS = 90
NONE = "none"  # the filter value for "no route / no state / no customer on file"

SMALL_SAMPLE = 20  # a rate on fewer deliveries than this is flagged, and sorts after the others
OPEN_LONG_HOURS = 8  # "cases open more than 8h"

# (key, label, from hour, to hour): age since detection, to hour exclusive; None = no upper end.
AGING_BUCKETS = (
    ("under_2h", "Under 2h", 0, 2),
    ("2h_to_8h", "2–8h", 2, 8),
    ("8h_to_24h", "8–24h", 8, 24),
    ("over_24h", "Over 24h", 24, None),
)
# (key, label, from hour, to hour) of the Eastern clock.
DAYPARTS = (
    ("night", "Night (0–6)", 0, 6),
    ("morning", "Morning (6–12)", 6, 12),
    ("afternoon", "Afternoon (12–18)", 12, 18),
    ("evening", "Evening (18–24)", 18, 24),
)
DAYPART_KEYS = tuple(d[0] for d in DAYPARTS)
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")  # 0 = Monday

# Highlights (see _highlights): a type at least HIGHLIGHT_MIN_RATIO times as common in a
# group as elsewhere, on at least HIGHLIGHT_MIN_EXCEPTIONS cases and HIGHLIGHT_MIN_DELIVERIES deliveries.
HIGHLIGHT_MIN_EXCEPTIONS = 4
HIGHLIGHT_MIN_DELIVERIES = 10
HIGHLIGHT_MIN_RATIO = 2.0
HIGHLIGHT_CHILD_SHARE = 2 / 3  # an inner group holding this share of an outer group's cases replaces it
HIGHLIGHT_LIMIT = 5

LIST_LIMIT = 500  # case_list returns at most this many rows (count says how many matched)


# --- Time -----------------------------------------------------------------------------


def range_start(now: datetime, days: int) -> datetime:
    """Midnight Eastern at the start of the range: today and the `days - 1` days before it."""
    return eastern(to_eastern(now).date() - timedelta(days=days - 1), 0)


def weekday_and_daypart(moment: datetime) -> tuple[int, str]:
    local = to_eastern(moment)
    return local.weekday(), next(key for key, _, low, high in DAYPARTS if low <= local.hour < high)


def _offset_stretches(start: datetime, end: datetime) -> list[tuple[datetime, str]]:
    """[(from, SQLite modifier such as '-5 hours')] for each stretch of [start, end] with one
    Eastern UTC offset. US switches happen on the hour, so checking each hour finds them."""
    def modifier(moment: datetime) -> str:
        return f"{int(zone_at(moment).utcoffset(None).total_seconds() // 3600)} hours"

    stretches = [(start, modifier(start))]
    hour = start.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    while hour <= end:
        if modifier(hour) != stretches[-1][1]:
            stretches.append((hour, modifier(hour)))
        hour += timedelta(hours=1)
    return stretches


def _eastern_modifier_sql(column: str, start: datetime, end: datetime) -> tuple[str, tuple]:
    """A strftime modifier turning `column` (UTC) into Eastern time, for rows between start and end."""
    stretches = _offset_stretches(start, end)
    if len(stretches) == 1:
        return "?", (stretches[0][1],)
    sql, params = "CASE", []
    for (_, mod), (next_from, _) in zip(stretches, stretches[1:]):
        sql += f" WHEN {column} < ? THEN ?"
        params += [to_iso(next_from), mod]
    return sql + " ELSE ? END", (*params, stretches[-1][1])


# --- Reads ----------------------------------------------------------------------------
# Plain SQLite (no extensions, no window functions), so the same SQL runs on D1.


async def _carriers(db: Database) -> list[dict]:
    return await db.all("SELECT id, name, kind FROM carriers ORDER BY id")


async def _routes(db: Database) -> list[dict]:
    return await db.all("SELECT id, code, state, carrier_id FROM routes ORDER BY code")


async def _deliveries_by_place(db: Database, start: str, end: str) -> list[dict]:
    """Orders placed in the range, counted per route, city, state and customer segment."""
    return await db.all(
        "SELECT o.route_id, o.city, o.state, c.segment, COUNT(*) AS n FROM orders o"
        " LEFT JOIN customers c ON c.id = o.customer_id"
        " WHERE o.created_at >= ? AND o.created_at <= ?"
        " GROUP BY o.route_id, o.city, o.state, c.segment",
        (start, end),
    )


async def _deliveries_by_weekday(db: Database, start: datetime, end: datetime) -> list[dict]:
    """Orders placed in the range, counted per route and Eastern weekday (dow: 0 = Sunday)."""
    modifier, params = _eastern_modifier_sql("o.created_at", start, end)
    return await db.all(
        f"SELECT o.route_id, CAST(strftime('%w', o.created_at, {modifier}) AS INTEGER) AS dow, COUNT(*) AS n"
        " FROM orders o WHERE o.created_at >= ? AND o.created_at <= ?"
        " GROUP BY o.route_id, dow",
        (*params, to_iso(start), to_iso(end)),
    )


async def _cases(db: Database, start: str, today: str) -> list[dict]:
    """Cases detected in the range, plus every unresolved case and every case resolved today."""
    return await db.all(
        "SELECT e.id, e.type, e.status, e.outcome, e.detected_at, e.resolved_at,"
        " o.route_id, r.carrier_id, o.city, o.state, c.segment"
        " FROM exceptions e JOIN orders o ON o.id = e.order_id"
        " LEFT JOIN customers c ON c.id = o.customer_id"
        " LEFT JOIN routes r ON r.id = o.route_id"
        " WHERE e.detected_at >= ? OR e.status != 'resolved' OR e.resolved_at >= ?",
        (start, today),
    )


# --- Small helpers ----------------------------------------------------------------------


def rate(exceptions: int, deliveries: int) -> float | None:
    return round(100 * exceptions / deliveries, 1) if deliveries else None


def measure(exceptions: int, deliveries: int) -> dict:
    """A count with the rate it gives and the counts behind it."""
    return {
        "exceptions": exceptions,
        "deliveries": deliveries,
        "rate_per_100": rate(exceptions, deliveries),
        "small_sample": deliveries < SMALL_SAMPLE,
    }


def rate_order(item: dict) -> tuple:
    """High to low by rate; small samples and rates on no deliveries after the rest."""
    return (item["small_sample"], -(item["rate_per_100"] or 0), -item["exceptions"], item["label"])


def median_minutes(durations: list[float]) -> int | None:
    return round(statistics.median(durations)) if durations else None


def _minutes(start: str, end: str) -> float:
    return (parse_iso(end) - parse_iso(start)).total_seconds() / 60


# --- The summary --------------------------------------------------------------------------


class _Places:
    """Carriers and routes, and the group (key, label, filter, extras) of a case or delivery in each dimension."""

    def __init__(self, carriers: list[dict], routes: list[dict]):
        self.carriers = {c["id"]: c for c in carriers}
        self.routes = {r["id"]: r for r in routes}
        self.company_id = next((c["id"] for c in carriers if c["kind"] == "company"), None)

    def carrier_of(self, route_id: int | None) -> int | None:
        return self.routes[route_id]["carrier_id"] if route_id in self.routes else self.company_id

    @staticmethod
    def carrier_filter(carrier_id: int | None) -> dict:
        """Cases of this carrier. No carrier only happens to orders with no route when there is no company carrier."""
        return {"carrier_id": carrier_id} if carrier_id is not None else {"route": NONE}

    def carrier_ref(self, carrier_id: int | None) -> dict | None:
        carrier = self.carriers.get(carrier_id)
        return {"id": carrier["id"], "name": carrier["name"], "kind": carrier["kind"]} if carrier else None

    def group(self, dimension: str, place: dict) -> tuple:
        """The group key of a row with route_id, city, state, segment in this dimension."""
        if dimension == "carrier":
            return (self.carrier_of(place["route_id"]),)
        if dimension == "route":
            return (place["route_id"] if place["route_id"] in self.routes else None,)
        if dimension == "city":
            return (place["city"], place["state"])
        return (place["segment"],)  # segment

    def describe(self, dimension: str, key: tuple) -> dict:
        """{key, label, filter, **extras} for a group."""
        if dimension == "carrier":
            carrier = self.carrier_ref(key[0])
            name = carrier["name"] if carrier else "Unknown carrier"
            return {"key": str(key[0]) if carrier else NONE, "label": name, "filter": self.carrier_filter(key[0]),
                    "carrier": carrier}
        if dimension == "route":
            route = self.routes.get(key[0])
            if route is None:
                return {"key": NONE, "label": "No route", "filter": {"route": NONE}, "route": None, "carrier": None}
            return {"key": route["code"], "label": route["code"], "filter": {"route": route["code"]},
                    "route": {"code": route["code"], "state": route["state"]},
                    "carrier": self.carrier_ref(route["carrier_id"])}
        if dimension == "city":
            city, state = key
            label = f"{city}, {state}" if state else city
            return {"key": label, "label": label, "filter": {"city": city, "state": state or NONE},
                    "city": city, "state": state}
        segment = key[0]
        return {"key": segment or NONE, "label": SEGMENT_LABELS.get(segment, "No customer on file"),
                "filter": {"segment": segment or NONE}, "segment": segment}


DIMENSIONS = ("carrier", "route", "city", "segment")


def _with(base: dict, **more) -> dict:
    return {**base, **{k: v for k, v in more.items() if v is not None}}


async def summary(db: Database, days: int, now: datetime) -> dict:
    """The dashboard: headline tiles, aging, recurring causes, timing, outcomes, highlights."""
    start, today = range_start(now, days), start_of_today(now)
    start_iso, now_iso, today_iso = to_iso(start), to_iso(now), to_iso(today)
    places = _Places(await _carriers(db), await _routes(db))
    place_counts = await _deliveries_by_place(db, start_iso, now_iso)
    weekday_counts = await _deliveries_by_weekday(db, start, now)
    cases = await _cases(db, start_iso, today_iso)

    base = {"days": days}
    in_range = [c for c in cases if c["detected_at"] >= start_iso]
    unresolved = [c for c in cases if c["status"] != "resolved"]
    resolved_in_range = [c for c in in_range if c["status"] == "resolved"]
    total_deliveries = sum(row["n"] for row in place_counts)

    return {
        "generated_at": now_iso,
        "range": {
            "days": days,
            "from": start_iso,
            "to": now_iso,
            "from_date": to_eastern(start).date().isoformat(),
            "to_date": to_eastern(now).date().isoformat(),
            "time_zone": "US Eastern",
            "today_from": today_iso,
        },
        "totals": {**measure(len(in_range), total_deliveries), "filter": base},
        "headline": _headline(cases, in_range, unresolved, resolved_in_range, now, today_iso, base),
        "aging": _aging(unresolved, now),
        "causes": _causes(places, place_counts, in_range, total_deliveries, base),
        "timing": _timing(places, weekday_counts, in_range, base),
        "outcomes": _outcomes(in_range, resolved_in_range, base),
        "highlights": _highlights(places, place_counts, weekday_counts, in_range, base),
    }


def _headline(cases, in_range, unresolved, resolved_in_range, now, today_iso, base) -> dict:
    long_ago = to_iso(now - timedelta(hours=OPEN_LONG_HOURS))
    return {
        "open": {"value": len(unresolved), "filter": {"status": "unresolved"}},
        "opened_today": {"value": sum(1 for c in in_range if c["detected_at"] >= today_iso), "filter": {"days": 1}},
        "resolved_today": {
            "value": sum(1 for c in cases if c["status"] == "resolved" and c["resolved_at"] >= today_iso),
            "filter": {"resolved_days": 1},
        },
        "median_resolve_minutes": {
            "value": median_minutes([_minutes(c["detected_at"], c["resolved_at"]) for c in resolved_in_range]),
            "sample": len(resolved_in_range),
            "filter": {**base, "status": "resolved"},
        },
        "open_over_8h": {
            "value": sum(1 for c in unresolved if c["detected_at"] <= long_ago),
            "filter": {"status": "unresolved", "min_age_hours": OPEN_LONG_HOURS},
        },
    }


def _aging(unresolved: list[dict], now: datetime) -> dict:
    ages = [(now - parse_iso(c["detected_at"])).total_seconds() / 3600 for c in unresolved]
    buckets = []
    for key, label, low, high in AGING_BUCKETS:
        buckets.append({
            "key": key,
            "label": label,
            "min_hours": low,
            "max_hours": high,
            "count": sum(1 for age in ages if age >= low and (high is None or age < high)),
            "filter": _with({"status": "unresolved", "min_age_hours": low}, max_age_hours=high),
        })
    return {"total": len(unresolved), "buckets": buckets}


def _type_counts(cases: list[dict]) -> dict[str, int]:
    counts = dict.fromkeys(TYPES, 0)
    for case in cases:
        counts[case["type"]] += 1
    return counts


def _causes(places: _Places, place_counts, in_range, total_deliveries, base) -> dict:
    causes = {}
    for dimension in DIMENSIONS:
        deliveries: dict[tuple, int] = {}
        for row in place_counts:
            key = places.group(dimension, row)
            deliveries[key] = deliveries.get(key, 0) + row["n"]
        grouped: dict[tuple, list[dict]] = {}
        for case in in_range:
            grouped.setdefault(places.group(dimension, case), []).append(case)
        if dimension == "carrier":  # every carrier, even one with nothing in the range
            for carrier_id in places.carriers:
                deliveries.setdefault((carrier_id,), 0)
        if dimension == "segment":
            for segment in SEGMENTS:
                deliveries.setdefault((segment,), 0)
        rows = []
        for key in set(deliveries) | set(grouped):
            group = places.describe(dimension, key)
            n = deliveries.get(key, 0)
            group_filter = {**base, **group["filter"]}
            counts = _type_counts(grouped.get(key, []))
            by_type = [
                {"type": t, "label": TYPE_LABELS[t], **measure(count, n), "filter": {**group_filter, "type": t}}
                for t, count in counts.items() if count
            ]
            by_type.sort(key=lambda item: (-item["exceptions"], TYPES.index(item["type"])))
            rows.append({**group, **measure(sum(counts.values()), n), "filter": group_filter, "by_type": by_type})
        causes[f"by_{dimension}"] = sorted(rows, key=rate_order)

    # By type, overall and per carrier (the same type x carrier numbers, seen from the type).
    carrier_deliveries: dict[int | None, int] = {}
    for row in place_counts:
        carrier_id = places.carrier_of(row["route_id"])
        carrier_deliveries[carrier_id] = carrier_deliveries.get(carrier_id, 0) + row["n"]
    rows = []
    for t, count in _type_counts(in_range).items():
        per_carrier = []
        for carrier_id in places.carriers:
            n = sum(1 for c in in_range if c["type"] == t and places.carrier_of(c["route_id"]) == carrier_id)
            per_carrier.append({
                "carrier": places.carrier_ref(carrier_id), "label": places.carriers[carrier_id]["name"],
                **measure(n, carrier_deliveries.get(carrier_id, 0)),
                "filter": {**base, "type": t, **places.carrier_filter(carrier_id)},
            })
        rows.append({
            "type": t, "label": TYPE_LABELS[t], **measure(count, total_deliveries),
            "filter": {**base, "type": t}, "by_carrier": sorted(per_carrier, key=rate_order),
        })
    causes["by_type"] = sorted(rows, key=rate_order)
    return causes


def _carrier_weekday_deliveries(places: _Places, weekday_counts: list[dict]) -> dict[tuple, int]:
    """{(carrier id, weekday with 0 = Monday): orders placed}."""
    out: dict[tuple, int] = {}
    for row in weekday_counts:
        key = (places.carrier_of(row["route_id"]), (row["dow"] + 6) % 7)
        out[key] = out.get(key, 0) + row["n"]
    return out


def _timing(places: _Places, weekday_counts, in_range, base) -> dict:
    """When cases are detected: type x carrier x weekday x time of day, non-empty cells only.

    Sorted by count (a timing histogram); rate_per_100 counts the cell against all
    the carrier's deliveries placed on that weekday (orders don't have a time of day
    the way a missed pickup does)."""
    deliveries = _carrier_weekday_deliveries(places, weekday_counts)
    cells: dict[tuple, int] = {}
    for case in in_range:
        weekday, daypart = weekday_and_daypart(parse_iso(case["detected_at"]))
        key = (case["type"], places.carrier_of(case["route_id"]), weekday, daypart)
        cells[key] = cells.get(key, 0) + 1
    rows = []
    for (t, carrier_id, weekday, daypart), count in cells.items():
        rows.append({
            "type": t, "type_label": TYPE_LABELS[t], "carrier": places.carrier_ref(carrier_id),
            "weekday": weekday, "weekday_label": WEEKDAYS[weekday],
            "daypart": daypart, "daypart_label": DAYPARTS[DAYPART_KEYS.index(daypart)][1],
            **measure(count, deliveries.get((carrier_id, weekday), 0)),
            "filter": {**base, "type": t, **places.carrier_filter(carrier_id), "weekday": weekday, "daypart": daypart},
        })
    rows.sort(key=lambda r: (-r["exceptions"], -(r["rate_per_100"] or 0), r["weekday"],
                             DAYPART_KEYS.index(r["daypart"]), r["type"], (r["carrier"] or {}).get("id") or 0))
    return {
        "weekdays": [{"weekday": i, "label": label} for i, label in enumerate(WEEKDAYS)],
        "dayparts": [{"key": key, "label": label, "from_hour": low, "to_hour": high} for key, label, low, high in DAYPARTS],
        "cells": rows,
    }


def _outcomes(in_range, resolved_in_range, base) -> dict:
    total = len(resolved_in_range)
    by_outcome = []
    for outcome in OUTCOMES:
        count = sum(1 for c in resolved_in_range if c["outcome"] == outcome)
        if count:
            by_outcome.append({
                "outcome": outcome, "label": OUTCOME_LABELS[outcome], "count": count,
                "share": round(100 * count / total, 1), "filter": {**base, "status": "resolved", "outcome": outcome},
            })
    by_outcome.sort(key=lambda o: (-o["count"], OUTCOMES.index(o["outcome"])))

    by_type = []
    for t in TYPES:
        cases = [c for c in in_range if c["type"] == t]
        if not cases:
            continue
        done = [c for c in cases if c["status"] == "resolved"]
        outcomes = [
            {"outcome": o, "label": OUTCOME_LABELS[o], "count": n}
            for o in OUTCOMES if (n := sum(1 for c in done if c["outcome"] == o))
        ]
        by_type.append({
            "type": t, "label": TYPE_LABELS[t], "exceptions": len(cases), "resolved": len(done),
            "median_resolve_minutes": median_minutes([_minutes(c["detected_at"], c["resolved_at"]) for c in done]),
            "outcomes": sorted(outcomes, key=lambda o: -o["count"]),
            "filter": {**base, "type": t, "status": "resolved"},
        })
    by_type.sort(key=lambda r: (r["median_resolve_minutes"] is None, -(r["median_resolve_minutes"] or 0), r["type"]))
    return {"resolved": total, "unresolved": len(in_range) - total, "by_outcome": by_outcome, "by_type": by_type}


# --- Highlights -----------------------------------------------------------------------------

TYPE_PLURALS = {
    "delay": "delays",
    "failed_attempt": "failed attempts",
    "wrong_address": "wrong addresses",
    "damaged": "damaged deliveries",
    "refused": "refusals",
    "missed_pickup": "missed pickups",
    "other": "other exceptions",
}


def _highlight(kind, dimension, group, t, a, n, rest_a, rest_n, filt, **extra) -> dict | None:
    """A candidate when the group has enough cases and deliveries, there is a rest to
    compare with, and the group's rate is at least HIGHLIGHT_MIN_RATIO times the rest's.
    With none at all in the rest, `ratio` is None and ranking counts the rest as half a case."""
    if a < HIGHLIGHT_MIN_EXCEPTIONS or n < HIGHLIGHT_MIN_DELIVERIES or rest_n <= 0:
        return None
    rank_ratio = (a / n) / (max(rest_a, 0.5) / rest_n)
    if rank_ratio < HIGHLIGHT_MIN_RATIO:
        return None
    return {
        "kind": kind, "dimension": dimension, "key": group["key"], "label": group["label"],
        "type": t, "type_label": TYPE_LABELS[t],
        **measure(a, n),
        "rest": measure(rest_a, rest_n),
        "ratio": round((a / n) / (rest_a / rest_n), 1) if rest_a else None,
        "rank_ratio": rank_ratio,
        "filter": filt,
        **extra,
    }


def _summary_text(label: str, item: dict, rest_name: str) -> str:
    compared = (f"{item['ratio']:g}x {rest_name} ({item['rest']['rate_per_100']:g} per 100)" if item["ratio"]
                else f"none {rest_name}")
    return (f"{label}: {item['exceptions']} {TYPE_PLURALS[item['type']]} in {item['deliveries']} deliveries"
            f" ({item['rate_per_100']:g} per 100), {compared}")


def _highlights(places: _Places, place_counts, weekday_counts, in_range, base) -> list[dict]:
    """Where a type of exception is far more common than elsewhere, most striking (highest ratio) first.

    - A group (carrier, route, city, segment) is compared with the other deliveries
      on carriers that had this type at all in the range. Like with like: failed
      attempts come from fleet drivers only, so contract carriers aren't the yardstick.
      `deliveries` and `rest.deliveries` count those carriers' deliveries only.
    - A carrier's weekday is compared with the same carrier's other weekdays.
    - With none at all in the rest, `ratio` is None ("none elsewhere"); ranking then
      counts the rest as half a case, so 3 of 3 doesn't outrank a big real pattern.
    - Groups inside groups (a city on one route, a route, a carrier's weekday, all
      inside a carrier): when both stand out for the same type and the inner one
      holds at least HIGHLIGHT_CHILD_SHARE of the outer one's cases, only the inner
      one is kept: it says where the problem is (Elizabeth, not NJ-7 or the fleet).
      An inner group with fewer cases is shown next to the outer one.
    """
    found = []  # (highlight, its own id, ids of the groups it sits inside)
    city_routes: dict[tuple, set] = {}
    for row in [*place_counts, *in_range]:
        city_routes.setdefault((row["city"], row["state"]), set()).add(row["route_id"])
    carriers_with = {t: {places.carrier_of(c["route_id"]) for c in in_range if c["type"] == t} for t in TYPES}

    for dimension in DIMENSIONS:
        counts: dict[tuple, dict[str, int]] = {}
        for case in in_range:
            counts.setdefault(places.group(dimension, case), dict.fromkeys(TYPES, 0))[case["type"]] += 1
        for t in TYPES:
            peers = carriers_with[t]
            deliveries: dict[tuple, int] = {}
            for row in place_counts:
                if places.carrier_of(row["route_id"]) in peers:
                    key = places.group(dimension, row)
                    deliveries[key] = deliveries.get(key, 0) + row["n"]
            peer_deliveries = sum(deliveries.values())
            type_total = sum(by_type[t] for by_type in counts.values())
            for key, by_type in counts.items():
                a, n = by_type[t], deliveries.get(key, 0)
                group = places.describe(dimension, key)
                item = _highlight("group", dimension, group, t, a, n, type_total - a, peer_deliveries - n,
                                  {**base, **group["filter"], "type": t})
                if item is None:
                    continue
                parents = set()
                if dimension == "route" and key[0] is not None:
                    parents = {("carrier", (places.carrier_of(key[0]),))}
                elif dimension == "city" and len(city_routes.get(key, ())) == 1:
                    (route_id,) = city_routes[key]
                    parents = {("route", (route_id if route_id in places.routes else None,)),
                               ("carrier", (places.carrier_of(route_id),))}
                label = group["label"]
                if dimension == "route" and group["carrier"]:
                    label = f"{label} ({group['carrier']['name']})"
                elif dimension == "city" and len(city_routes.get(key, ())) == 1:
                    route = places.routes.get(next(iter(city_routes[key])))
                    if route:
                        label = f"{label} (route {route['code']}, {places.carriers[route['carrier_id']]['name']})"
                item["summary"] = _summary_text(label, item, "elsewhere")
                found.append((item, (dimension, key), parents))

    # A carrier's weekday against the same carrier's other weekdays.
    weekday_deliveries = _carrier_weekday_deliveries(places, weekday_counts)
    carrier_totals: dict[int | None, int] = {}
    for (carrier_id, _), n in weekday_deliveries.items():
        carrier_totals[carrier_id] = carrier_totals.get(carrier_id, 0) + n
    cells: dict[tuple, list[str]] = {}
    for case in in_range:
        weekday, daypart = weekday_and_daypart(parse_iso(case["detected_at"]))
        cells.setdefault((places.carrier_of(case["route_id"]), case["type"], weekday), []).append(daypart)
    carrier_type_totals: dict[tuple, int] = {}
    for (carrier_id, t, _), dayparts in cells.items():
        carrier_type_totals[(carrier_id, t)] = carrier_type_totals.get((carrier_id, t), 0) + len(dayparts)
    for (carrier_id, t, weekday), dayparts in cells.items():
        n = weekday_deliveries.get((carrier_id, weekday), 0)
        carrier = places.describe("carrier", (carrier_id,))
        group = {"key": f"{carrier['key']}:{weekday}", "label": f"{carrier['label']} on {WEEKDAYS[weekday]}s"}
        peak = max(DAYPART_KEYS, key=lambda d: (dayparts.count(d), -DAYPART_KEYS.index(d)))
        day_filter = {**base, "type": t, **places.carrier_filter(carrier_id), "weekday": weekday}
        item = _highlight(
            "weekday", "carrier_weekday", group, t, len(dayparts), n,
            carrier_type_totals[(carrier_id, t)] - len(dayparts), carrier_totals.get(carrier_id, 0) - n, day_filter,
            carrier=carrier["carrier"], weekday=weekday, weekday_label=WEEKDAYS[weekday],
            peak_daypart={"key": peak, "label": DAYPARTS[DAYPART_KEYS.index(peak)][1],
                          "count": dayparts.count(peak), "filter": {**day_filter, "daypart": peak}},
        )
        if item:
            text = _summary_text(group["label"], item, "on their other days")
            item["summary"] = f"{text}; {dayparts.count(peak)} of {len(dayparts)} in the {peak}"
            found.append((item, ("carrier_weekday", (carrier_id, weekday)), {("carrier", (carrier_id,))}))

    by_id = {(me, item["type"]): item for item, me, _ in found}
    explained = {
        (p, item["type"]) for item, _, parents in found for p in parents
        if (p, item["type"]) in by_id and item["exceptions"] >= HIGHLIGHT_CHILD_SHARE * by_id[(p, item["type"])]["exceptions"]
    }
    kept = [item for item, me, _ in found if (me, item["type"]) not in explained]
    kept.sort(key=lambda h: (-h["rank_ratio"], -h["exceptions"], h["label"], h["type"]))
    return [{k: v for k, v in h.items() if k != "rank_ratio"} for h in kept[:HIGHLIGHT_LIMIT]]


# --- The drill-down -------------------------------------------------------------------------


async def case_list(db: Database, f: dict, now: datetime) -> dict:
    """The cases behind a dashboard number, as queue rows, newest detection first.

    `f` holds the filter parameters (see routers/analytics.py); missing ones don't filter.
    """
    where, params = [], []
    if f.get("days"):
        where.append("e.detected_at >= ?")
        params.append(to_iso(range_start(now, f["days"])))
    if f.get("resolved_days"):
        where.append("e.status = 'resolved' AND e.resolved_at >= ?")
        params.append(to_iso(range_start(now, f["resolved_days"])))
    if f.get("status") == "unresolved":
        where.append("e.status != 'resolved'")
    elif f.get("status"):
        where.append("e.status = ?")
        params.append(f["status"])
    for column, name in (("e.type", "type"), ("e.outcome", "outcome"), ("o.city", "city")):
        if f.get(name):
            where.append(f"{column} = ?")
            params.append(f[name])
    for column, name in (("r.code", "route"), ("o.state", "state"), ("c.segment", "segment")):
        if f.get(name) == NONE:
            where.append(f"{column} IS NULL")
        elif f.get(name):
            where.append(f"{column} = ?")
            params.append(f[name])
    if f.get("carrier_id"):
        where.append("COALESCE(r.carrier_id, (SELECT id FROM carriers WHERE kind = 'company')) = ?")
        params.append(f["carrier_id"])
    sql = f"SELECT {repo._CASE_COLUMNS}{repo._CASE_JOINS}"
    if where:
        sql += " WHERE " + " AND ".join(f"({w})" for w in where)
    cases = await db.all(sql + " ORDER BY e.detected_at DESC, e.id DESC", tuple(params))

    def keep(case: dict) -> bool:
        detected = parse_iso(case["detected_at"])
        weekday, daypart = weekday_and_daypart(detected)
        age = (now - detected).total_seconds() / 3600
        return (
            (f.get("weekday") is None or weekday == f["weekday"])
            and (f.get("daypart") is None or daypart == f["daypart"])
            and (f.get("min_age_hours") is None or age >= f["min_age_hours"])
            and (f.get("max_age_hours") is None or age < f["max_age_hours"])
        )

    matched = [case for case in cases if keep(case)]
    return {
        "generated_at": to_iso(now),
        "filter": {k: v for k, v in f.items() if v is not None},
        "count": len(matched),
        "truncated": len(matched) > LIST_LIMIT,
        "rows": [queue.queue_row(case, now) for case in matched[:LIST_LIMIT]],
    }
