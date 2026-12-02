"""The case timeline (FR-4): everything known about a case, from every source,
merged into one list sorted by time (oldest first).

Four sources, each entry labelled with it and with who did it:

- event    the order's shipment events (driver app, store, carrier portal, system).
           All of the order's events, also those from before the case opened,
           because they are what happened to the delivery.
- ticket   customer-service tickets on this case, with the customer's words and
           what the sentiment model made of them (`sentiment`)
- action   the case history (exception_actions): opened, assigned, status and
           type changes, work actions, notes
- message  customer updates sent from this case

A ticket and a sent update each also have a line in the case history
(`ticket_added`, `message_sent`). Those lines say the same thing as the ticket
or message entry itself, with less in it, so the timeline shows the entry and
leaves those lines out. Everything else in the history is shown.

Ties (same second) keep a fixed order: event, ticket, action, message, then id,
so a driver's report comes before the case it opened.
"""

import json

from app.exceptions.constants import ACTION_LABELS, EVENT_LABELS, TYPE_LABELS
from app.exceptions.priority import sentiment_points

SOURCE_ORDER = {"event": 0, "ticket": 1, "action": 2, "message": 3}
FOLDED_ACTIONS = ("ticket_added", "message_sent")  # shown as their ticket or message instead

SYSTEM = {"kind": "system", "id": None, "name": "RouteWise", "role": None}


def staff_actor(staff_id: int | None, name: str | None, role: str | None) -> dict:
    if staff_id is None:
        return SYSTEM
    return {"kind": "staff", "id": staff_id, "name": name or f"Staff #{staff_id}", "role": role}


def event_actor(event: dict, carrier_name: str | None) -> dict:
    source = event["source"]
    if source == "driver_app":
        return {"kind": "driver", "id": event.get("driver_id"), "name": event.get("driver_name") or "Driver", "role": None}
    if source == "store":
        return {"kind": "store", "id": None, "name": "Store website", "role": None}
    if source == "carrier_portal":
        return {"kind": "carrier", "id": None, "name": carrier_name or "Carrier", "role": None}
    if source == "cs_ticket":
        return {"kind": "customer_service", "id": None, "name": "Customer service", "role": None}
    return SYSTEM


def ticket_sentiment(ticket: dict) -> dict:
    """{status, negativity, label, scores, points} for one ticket (the points it would give its case)."""
    status = ticket.get("sentiment_status") or "none"
    scores = ticket.get("sentiment_scores")
    scores = json.loads(scores) if isinstance(scores, str) else scores
    analyzed = status == "analyzed"
    return {
        "status": status,
        "negativity": ticket.get("sentiment") if analyzed else None,
        "label": ticket.get("sentiment_label") if analyzed else None,
        "scores": scores if analyzed else None,
        "points": sentiment_points(ticket.get("sentiment")) if analyzed else 0,
    }


def entry(source: str, row_id: int, at: str, kind: str, title: str, note: str | None, actor: dict,
          origin: str | None = None, from_status: str | None = None, to_status: str | None = None,
          imported_from: str | None = None, sentiment: dict | None = None) -> dict:
    return {
        "id": f"{source}:{row_id}",
        "at": at,
        "source": source,
        "kind": kind,
        "title": title,
        "note": note,
        "actor": actor,
        "origin": origin,
        "from_status": from_status,
        "to_status": to_status,
        "imported_from": imported_from,
        "sentiment": sentiment,
    }


def build(events: list[dict], tickets: list[dict], actions: list[dict], messages: list[dict],
          carrier_name: str | None = None) -> list[dict]:
    """Rows from repo.order_events, case_tickets, case_actions and case_messages -> timeline entries."""
    entries = [
        entry("event", e["id"], e["occurred_at"], e["event_type"], EVENT_LABELS.get(e["event_type"], e["event_type"]),
              e["note"], event_actor(e, carrier_name), origin=e["source"], imported_from=e.get("imported_from"))
        for e in events
    ]
    for t in tickets:
        actor = (staff_actor(t["staff_id"], t["staff_name"], t["staff_role"]) if t["staff_id"] is not None
                 else {"kind": "import", "id": None, "name": t.get("imported_from") or "CSV import", "role": None})
        entries.append(entry("ticket", t["id"], t["created_at"], t["category"],
                             f"Customer ticket: {TYPE_LABELS[t['category']].lower()}", t["customer_text"], actor,
                             imported_from=t.get("imported_from"), sentiment=ticket_sentiment(t)))
    for a in actions:
        if a["action_type"] in FOLDED_ACTIONS:
            continue
        entries.append(entry("action", a["id"], a["created_at"], a["action_type"],
                             ACTION_LABELS.get(a["action_type"], a["action_type"]), a["note"],
                             staff_actor(a["staff_id"], a["staff_name"], a["staff_role"]),
                             from_status=a["from_status"], to_status=a["to_status"]))
    for m in messages:
        entries.append(entry("message", m["id"], m["created_at"], "customer_update", "Customer update sent", m["body"],
                             staff_actor(m["staff_id"], m["staff_name"], m["staff_role"])))
    return sorted(entries, key=lambda e: (e["at"], SOURCE_ORDER[e["source"]], int(e["id"].split(":")[1])))
