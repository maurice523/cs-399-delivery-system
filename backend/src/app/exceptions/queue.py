"""The exception queue (FR-2, FR-3): the views dispatchers and customer service work from.

Reading the queue first runs the delay rule, then scores every case at this
moment. Open views sort by score, highest first, ties to the oldest case;
"Resolved today" sorts by when each case was closed, newest first.
"""

from datetime import datetime

from app import repo
from app.db import Database, to_iso
from app.exceptions import cases, priority, recommend
from app.local_time import parse_iso, start_of_today

VIEWS = ("mine", "unassigned", "all_open", "waiting", "resolved_today")
DEFAULT_VIEW = "all_open"


def in_view(view: str, row: dict, user_id: int) -> bool:
    if view == "resolved_today":
        return row["status"] == "resolved"  # the read only returns those resolved today
    if row["status"] == "resolved":
        return False
    if view == "mine":
        return row["owner"] is not None and row["owner"]["id"] == user_id
    if view == "unassigned":
        return row["owner"] is None
    if view == "waiting":
        return row["status"] == "waiting"
    return True  # all_open


def queue_row(case: dict, now: datetime) -> dict:
    """One queue row: the case, who and what it's about, its score with every factor,
    and the recommended next action (rule and text; the case page has the full prefill)."""
    ended = parse_iso(case["resolved_at"]) if case["resolved_at"] else now
    age = int((ended - parse_iso(case["detected_at"])).total_seconds() // 60)
    return {
        "id": case["id"],
        "order_id": case["order_id"],
        "tracking_number": case["tracking_number"],
        "order_status": case["order_status"],
        "type": case["type"],
        "status": case["status"],
        "waiting_on": case["waiting_on"],
        "waiting_since": case["waiting_since"] if case["status"] == "waiting" else None,
        "owner": {"id": case["owner_id"], "name": case["owner_name"]} if case["owner_id"] else None,
        "customer": {"id": case["customer_id"], "name": case["customer_name"], "segment": case["segment"]},
        "route": (
            {"code": case["route_code"], "carrier": case["carrier_name"], "carrier_kind": case["carrier_kind"]}
            if case["route_code"]
            else None
        ),
        "city": case["city"],
        "state": case["state"],
        "promised_by": case["promised_by"],
        "detected_at": case["detected_at"],
        "detected_by": case["detected_by"],
        "age_minutes": max(age, 0),
        "resolved_at": case["resolved_at"],
        "outcome": case["outcome"],
        "version": case["version"],
        **priority.score(case, now),
        "next_action": next_action(case, now),
    }


def next_action(case: dict, now: datetime) -> dict:
    advice = recommend.recommend(case, now)
    return {"rule": advice["rule"], "action": advice["action"]}


def sort_rows(view: str, rows: list[dict]) -> list[dict]:
    if view == "resolved_today":
        return sorted(rows, key=lambda r: (r["resolved_at"], r["id"]), reverse=True)
    return sorted(rows, key=lambda r: (-r["score"], r["detected_at"], r["id"]))


async def load(db: Database, view: str, user_id: int, now: datetime) -> dict:
    """{view, generated_at, counts (rows in every view, for tab badges), rows}."""
    await cases.detect_delays(db, now)
    rows = [queue_row(case, now) for case in await repo.queue_cases(db, to_iso(start_of_today(now)))]
    return {
        "view": view,
        "generated_at": to_iso(now),
        "counts": {name: sum(1 for row in rows if in_view(name, row, user_id)) for name in VIEWS},
        "rows": sort_rows(view, [row for row in rows if in_view(view, row, user_id)]),
    }
