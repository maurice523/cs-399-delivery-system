"""30 days of delivery history with exceptions, plus the cases open right now.

    rows = build(now, staff_ids)   # {table: [row, ...]}
    stmts = insert_stmts(rows)     # one INSERT ... SELECT FROM json_each(?) per table (or chunk)

A fixed random seed makes the same `now` give the same data. Every time is
relative to `now`, so the data always looks current. Plain Python, no Faker,
so the Cloudflare Worker can run it for "Reset Seed Data".

Planted patterns, for the dashboard to reveal:
- Keystone Freight on PA-3 damages about 3x as many packages as anyone else.
- NJ-7 has a cluster of wrong-address failures in Elizabeth.
- Tri-State Couriers misses pickups on Friday afternoons.

Seeded orders are all finished (completed) except those behind the cases in
seed_data.RECENT_CASES and the contract-carrier orders in seed_data.IN_TRANSIT_ORDERS.
Those two lists have fixed tracking numbers (the sample CSV files use them); the
history's are drawn at random. What the drivers did in the history is only in
shipment_events. The recent cases' driver attempts also have their (ended)
assignment and delivery rows, written as services.report_result would have, so
an order held under review is a redelivery (repo.REDELIVERY) like a real one.
"""

import json
import random
from datetime import date, datetime, time, timedelta, timezone

from app import seed_data as data
from app.db import Stmt, to_iso
from app.exceptions.constants import (
    DRIVER_REASON_LABELS,
    DRIVER_REASONS,
    RULE_CARRIER_EVENT,
    RULE_CUSTOMER_TICKET,
    RULE_DRIVER_REPORT,
    RULE_PAST_PROMISED_BY,
)

RANDOM_SEED = 399
HISTORY_DAYS = 30
# History stays at least this far behind now; the last hours belong to seed_data.RECENT_CASES.
HISTORY_CLEARANCE = timedelta(hours=4)
# The seed's local time: US Eastern, standard time (it ignores daylight saving).
LOCAL = timezone(timedelta(hours=-5), "EST")
TRACKING_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"

ORDERS_PER_DAY = {0: (22, 26), 1: (22, 26), 2: (22, 26), 3: (22, 26), 4: (22, 26), 5: (10, 14), 6: (3, 6)}
FRIDAY = 4

# Chance that an order has an exception of each type.
FLEET_RATES = {
    "failed_attempt": 0.035,
    "delay": 0.025,
    "wrong_address": 0.012,
    "damaged": 0.008,  # found by the driver
    "customer_damage": 0.004,  # found by the customer after delivery
    "refused": 0.008,
    "other": 0.006,
}
CONTRACT_RATES = {"delay": 0.035, "missed_pickup": 0.015, "damaged": 0.012}
# The planted patterns.
PA3_DAMAGE_RATE = 0.05
ELIZABETH_WRONG_ADDRESS_RATE = 0.15
TRISTATE_FRIDAY_MISSED_PICKUP_RATE = 0.30

TICKET_CHANCE = {
    "delay": 0.45, "missed_pickup": 0.3, "failed_attempt": 0.35, "damaged": 0.5,
    "wrong_address": 0.2, "refused": 0.05, "other": 0.1,
}
TICKET_CATEGORY = {
    "delay": "delay", "missed_pickup": "delay", "failed_attempt": "failed_attempt", "damaged": "damaged",
    "wrong_address": "wrong_address", "refused": "other", "other": "other",
}
DRIVER_TEXT_CHANCE = 0.75  # the rest picked a reason but wrote nothing
REASON_FOR_TYPE = {case_type: reason for reason, case_type in DRIVER_REASONS.items()}
REASON_LABELS = DRIVER_REASON_LABELS

# Hours from detection to resolution (key accounts get 60% of it).
RESOLVE_HOURS = {
    "delay": (1, 5), "missed_pickup": (16, 26), "failed_attempt": (16, 30), "wrong_address": (3, 26),
    "damaged": (4, 48), "refused": (2, 24), "other": (1, 20),
}

COLUMNS = {
    "customers": ["id", "name", "phone", "segment"],
    "carriers": ["id", "name", "kind"],
    "routes": ["id", "code", "state", "carrier_id"],
    "orders": ["id", "tracking_number", "customer_name", "customer_phone", "address", "city",
               "package_description", "weight_kg", "status", "created_at", "updated_at",
               "customer_id", "route_id", "state", "promised_by"],
    "assigned_orders": ["id", "order_id", "driver_id", "assigned_at", "assigned_by", "is_active"],
    "deliveries": ["id", "assigned_order_id", "order_id", "driver_id", "started_at", "finished_at", "outcome",
                   "failure_reason", "reason_code"],
    "import_batches": ["id", "staff_id", "filename", "rows_ok", "rows_failed", "created_at"],
    "shipment_events": ["id", "order_id", "source", "event_type", "occurred_at", "note", "imported_batch_id"],
    "exceptions": ["id", "order_id", "type", "status", "waiting_on", "owner_id", "detected_at", "detected_by",
                   "resolved_at", "outcome",
                   "driver_text", "driver_sentiment", "driver_sentiment_label", "driver_sentiment_scores",
                   "driver_sentiment_status",
                   "cs_text", "cs_sentiment", "cs_sentiment_label", "cs_sentiment_scores", "cs_sentiment_status",
                   "version", "updated_at"],
    "tickets": ["id", "order_id", "exception_id", "staff_id", "imported_batch_id", "category", "customer_text",
                "created_at", "sentiment", "sentiment_label", "sentiment_scores", "sentiment_status"],
    "exception_actions": ["id", "exception_id", "staff_id", "action_type", "note", "from_status", "to_status",
                          "created_at"],
    "customer_messages": ["id", "exception_id", "staff_id", "body", "created_at"],
}
REFERENCE_TABLES = ["customers", "carriers", "routes"]
# Parents before children, so foreign keys hold.
DATA_TABLES = ["orders", "assigned_orders", "deliveries", "import_batches", "shipment_events", "exceptions", "tickets",
               "exception_actions", "customer_messages"]
CHUNK_ROWS = 300

ROUTES = {r["code"]: r for r in data.ROUTES}
CARRIERS = {c["id"]: c for c in data.CARRIERS}
CUSTOMERS = {c["id"]: c for c in data.CUSTOMERS}


def reference_rows() -> dict[str, list[dict]]:
    return {
        "customers": [dict(c) for c in data.CUSTOMERS],
        "carriers": [dict(c) for c in data.CARRIERS],
        "routes": [{k: r[k] for k in COLUMNS["routes"]} for r in data.ROUTES],
    }


def _table_stmts(verb: str, table: str, table_rows: list[dict], fixed: dict[str, str] | None = None) -> list[Stmt]:
    """One INSERT ... SELECT FROM json_each(?) per CHUNK_ROWS rows. `fixed` puts an SQL
    value in a column instead of the rows' own."""
    cols = COLUMNS[table]
    picks = ", ".join((fixed or {}).get(c, f"json_extract(value, '$[{i}]')") for i, c in enumerate(cols))
    return [
        Stmt(
            f"{verb} INTO {table} ({', '.join(cols)}) SELECT {picks} FROM json_each(?)",
            (json.dumps([[row.get(c) for c in cols] for row in table_rows[start : start + CHUNK_ROWS]],
                        separators=(",", ":")),),
        )
        for start in range(0, len(table_rows), CHUNK_ROWS)
    ]


def _attempt_stmts(verb: str, rows: dict[str, list[dict]]) -> list[Stmt]:
    """The assignments and deliveries, past the database's lifecycle rules the way a
    driver's run gets past them: trg_deliveries_need_active_assignment takes a delivery
    only on an active assignment, and an order has one active assignment at a time. So
    they go in by rounds (every order's first attempt, then every second one): each
    round's assignments active, then their deliveries, then the ended ones ended."""
    deliveries: dict[int, list[dict]] = {}
    for delivery in rows.get("deliveries", []):
        deliveries.setdefault(delivery["assigned_order_id"], []).append(delivery)
    rounds: list[list[dict]] = []
    seen: dict[int, int] = {}
    for assignment in sorted(rows.get("assigned_orders", []), key=lambda a: a["id"]):  # each order's in time order
        n = seen[assignment["order_id"]] = seen.get(assignment["order_id"], -1) + 1
        if n == len(rounds):
            rounds.append([])
        rounds[n].append(assignment)
    stmts = []
    for assignments in rounds:
        stmts += _table_stmts(verb, "assigned_orders", assignments, {"is_active": "1"})
        stmts += _table_stmts(verb, "deliveries", [d for a in assignments for d in deliveries.get(a["id"], [])])
        ended = [a["id"] for a in assignments if not a["is_active"]]
        if ended:
            stmts.append(Stmt("UPDATE assigned_orders SET is_active = 0 WHERE id IN (SELECT value FROM json_each(?))",
                              (json.dumps(ended),)))
    return stmts


def insert_stmts(rows: dict[str, list[dict]], or_ignore: bool = False) -> list[Stmt]:
    """INSERT statements for these rows: a JSON array of rows bound as one parameter
    per statement, so thousands of rows take a handful of statements on D1 too."""
    stmts = []
    verb = "INSERT OR IGNORE" if or_ignore else "INSERT"
    for table in REFERENCE_TABLES + DATA_TABLES:
        if table == "assigned_orders":
            stmts += _attempt_stmts(verb, rows)
        elif table != "deliveries":  # with their assignments
            stmts += _table_stmts(verb, table, rows.get(table, []))
    return stmts


def seeded_update(case_type: str, customer: dict, tracking: str, owner_name: str | None, actions: list,
                  at: datetime, waiting_on: str | None, outcome: str | None) -> str:
    """The customer update the template would have drafted at `at` (exceptions/messages.py),
    from the case's status and history then. The seed doesn't track where the order was
    at that moment, so the draft gives no ETA or delivery news."""
    # Imported here: services imports this module, and messages imports the case workspace,
    # which imports services.
    from app.exceptions import messages

    done = sorted((a for a in actions if a[0] <= at), key=lambda a: a[0])
    status = next((a[4] for a in reversed(done) if a[4]), "open")
    case = {
        "type": case_type, "status": status, "outcome": outcome,
        "waiting_on": (waiting_on or "customer") if status == "waiting" else None,
        "customer_name": customer["name"], "segment": customer["segment"], "tracking_number": tracking,
        "owner_name": owner_name, "order_status": None, "promised_by": None, "delivered_at": None,
        "logged_actions": ",".join(a[2] for a in done),
    }
    return messages.compose(case, at)["body"]

class _Builder:
    def __init__(self, now: datetime, staff_ids: dict[str, int], taken_tracking: set[str],
                 route_drivers: dict[int, int]):
        self.now = now
        self.staff = staff_ids
        self.route_drivers = route_drivers
        self.rng = random.Random(RANDOM_SEED)
        self.rows: dict[str, list[dict]] = {t: [] for t in DATA_TABLES}
        self.taken = set(taken_tracking) | set(data.FIXED_TRACKING)
        self.last_event: dict[int, str] = {}  # order id -> time of its latest event

    # --- helpers ---------------------------------------------------------------

    def add(self, table: str, **values) -> dict:
        """Store a row with the next id; returns the stored row."""
        values["id"] = len(self.rows[table]) + 1
        self.rows[table].append(values)
        return values

    def local(self, day: date, hour: int, minute: int = 0) -> datetime:
        return datetime.combine(day, time(hour, minute), LOCAL).astimezone(timezone.utc)

    def cap(self, moment: datetime, margin_min: int = 30) -> datetime:
        """History must stay in the past."""
        return min(moment, self.now - timedelta(minutes=margin_min))

    def tracking(self) -> str:
        while True:
            value = "TRK-" + "".join(self.rng.choices(TRACKING_ALPHABET, k=6))
            if value not in self.taken:
                self.taken.add(value)
                return value

    def pick_weighted(self, items: list, weights: list):
        return self.rng.choices(items, weights=weights, k=1)[0]

    def pick_route(self) -> dict:
        return self.pick_weighted(data.ROUTES, [r["weight"] for r in data.ROUTES])

    def pick_city(self, route: dict) -> str:
        return self.pick_weighted([c for c, _ in route["cities"]], [w for _, w in route["cities"]])

    def pick_customer(self) -> dict:
        return self.pick_weighted(data.CUSTOMERS, [data.SEGMENT_ORDER_WEIGHT[c["segment"]] for c in data.CUSTOMERS])

    def address(self) -> str:
        street = f"{self.rng.randint(10, 2899)} {self.rng.choice(data.STREETS)}"
        return street + (f" Apt {self.rng.randint(1, 12)}{self.rng.choice('ABCD')}" if self.rng.random() < 0.3 else "")

    def event(self, order_id: int, source: str, event_type: str, at: datetime, note: str | None = None) -> None:
        when = to_iso(at)
        self.add("shipment_events", order_id=order_id, source=source, event_type=event_type,
                 occurred_at=when, note=note, imported_batch_id=None)
        self.last_event[order_id] = max(when, self.last_event.get(order_id, when))

    def add_order(self, route: dict, city: str, customer: dict, package: str | None,
                  created: datetime, promised: datetime, status: str, tracking: str | None = None) -> dict:
        """An order and its order_placed event. `tracking` fixes the tracking number; a random one
        is drawn anyway, so the random sequence (and so the rest of the data) stays the same."""
        if package is None:
            package, low, high = self.rng.choice(data.PACKAGES)
        else:
            low, high = next((lo, hi) for name, lo, hi in data.PACKAGES if name == package)
        drawn = self.tracking()
        order = {
            "tracking_number": tracking or drawn, "customer_name": customer["name"],
            "customer_phone": customer["phone"], "address": self.address(), "city": city,
            "package_description": package, "weight_kg": round(self.rng.uniform(low, high), 1),
            "status": status, "created_at": to_iso(created), "updated_at": to_iso(created),
            "customer_id": customer["id"], "route_id": route["id"], "state": route["state"],
            "promised_by": to_iso(promised),
        }
        order = self.add("orders", **order)
        self.event(order["id"], "store", "order_placed", created)
        return order

    @staticmethod
    def sentiment(prefix: str, scored: dict | None) -> dict:
        if scored is None:
            return {f"{prefix}_text": None, f"{prefix}_sentiment": None, f"{prefix}_sentiment_label": None,
                    f"{prefix}_sentiment_scores": None, f"{prefix}_sentiment_status": "none"}
        return {f"{prefix}_text": scored["text"], f"{prefix}_sentiment": scored["negativity"],
                f"{prefix}_sentiment_label": scored["label"],
                f"{prefix}_sentiment_scores": json.dumps(scored["scores"]),
                f"{prefix}_sentiment_status": "analyzed"}

    def add_case(self, order: dict, case_type: str, detected_by: str, detected: datetime,
                 driver_scored: dict | None, tickets: list[tuple[dict, datetime, str]],
                 actions: list[tuple[datetime, str | None, str, str | None, str | None]],
                 status: str, owner: str | None, waiting_on: str | None,
                 outcome: str | None, resolved: datetime | None,
                 messages: list[tuple[datetime, str]]) -> int:
        """One case and its history. `actions` are (when, staff key or None, type, note, new status)."""
        cs_scored = max((t for t, _, _ in tickets), key=lambda t: t["negativity"], default=None)
        staff_writes = len(tickets) + len(messages) + sum(1 for a in actions if a[1] is not None)
        last = max([detected] + [t[1] for t in tickets] + [a[0] for a in actions] + [m[0] for m in messages])
        case_id = self.add(
            "exceptions", order_id=order["id"], type=case_type, status=status, waiting_on=waiting_on,
            owner_id=self.staff[owner] if owner else None, detected_at=to_iso(detected), detected_by=detected_by,
            resolved_at=to_iso(resolved) if resolved else None, outcome=outcome,
            **self.sentiment("driver", driver_scored), **self.sentiment("cs", cs_scored),
            version=1 + staff_writes, updated_at=to_iso(last),
        )["id"]
        log = [(detected, None, "opened", f"Opened by rule {detected_by}", None, "open")]
        for scored, at, staff in tickets:
            self.add("tickets", order_id=order["id"], exception_id=case_id, staff_id=self.staff[staff],
                     imported_batch_id=None, category=TICKET_CATEGORY[case_type],
                     customer_text=scored["text"], created_at=to_iso(at), sentiment=scored["negativity"],
                     sentiment_label=scored["label"], sentiment_scores=json.dumps(scored["scores"]),
                     sentiment_status="analyzed")
            log.append((at, staff, "ticket_added", f"Customer ticket: {TICKET_CATEGORY[case_type]}", None, None))
        owner_name = next((s["name"] for s in data.STAFF if s["key"] == owner), None)
        customer = CUSTOMERS[order["customer_id"]]
        for at, staff in messages:
            body = seeded_update(case_type, customer, order["tracking_number"], owner_name, actions, at,
                                 waiting_on, outcome)
            self.add("customer_messages", exception_id=case_id, staff_id=self.staff[staff], body=body,
                     created_at=to_iso(at))
            log.append((at, staff, "message_sent", "Customer update sent", None, None))
        current = "open"
        for at, staff, action_type, note, new_status in sorted(actions, key=lambda a: a[0]):
            from_status = current if new_status else None
            log.append((at, staff, action_type, note, from_status, new_status))
            current = new_status or current
        for at, staff, action_type, note, from_status, to_status in sorted(log, key=lambda e: e[0]):
            self.add("exception_actions", exception_id=case_id, staff_id=self.staff[staff] if staff else None,
                     action_type=action_type, note=note, from_status=from_status, to_status=to_status,
                     created_at=to_iso(at))
        return case_id

    # --- history ----------------------------------------------------------------

    def history(self) -> None:
        today = self.now.astimezone(LOCAL).date()
        for days_ago in range(HISTORY_DAYS, 0, -1):
            day = today - timedelta(days=days_ago)
            low, high = ORDERS_PER_DAY[day.weekday()]
            for _ in range(self.rng.randint(low, high)):
                self.history_order(day)

    def promised_for(self, day: date, segment: str) -> datetime:
        if segment == "occasional":
            due = day + timedelta(days=1)
            while due.weekday() == 6:  # no deliveries promised on a Sunday
                due += timedelta(days=1)
            return self.local(due, 17)
        return self.local(day, 17)

    def history_order(self, day: date) -> None:
        rng = self.rng
        route = self.pick_route()
        carrier = CARRIERS[route["carrier_id"]]
        fleet = carrier["kind"] == "company"
        city = self.pick_city(route)
        customer = self.pick_customer()
        created = self.local(day, 7) + timedelta(minutes=rng.randint(0, 270))
        promised = self.promised_for(day, customer["segment"])
        if promised > self.now - HISTORY_CLEARANCE:
            # History is finished business: a next-day promise that would land after now
            # (yesterday's, or Saturday's on a Monday morning) becomes a same-day one.
            promised = self.local(day, 17)
        delivered = max(promised - timedelta(minutes=rng.randint(20, 360)), created + timedelta(minutes=90))
        order = self.add_order(route, city, customer, None, created, promised, "completed")

        case_type = self.pick_exception(route, carrier, city, day)
        if case_type is None:
            self.delivered_normally(order, fleet, created, delivered)
        else:
            self.history_case(order, case_type, fleet, created, promised, delivered, day)
        order["updated_at"] = self.last_event[order["id"]]

    def pick_exception(self, route: dict, carrier: dict, city: str, day: date) -> str | None:
        if carrier["kind"] == "company":
            rates = dict(FLEET_RATES)
            if route["code"] == "NJ-7" and city == "Elizabeth":
                rates["wrong_address"] = ELIZABETH_WRONG_ADDRESS_RATE
        else:
            rates = dict(CONTRACT_RATES)
            if route["code"] == "PA-3":
                rates["damaged"] = PA3_DAMAGE_RATE
            if carrier["name"] == "Tri-State Couriers" and day.weekday() == FRIDAY:
                rates["missed_pickup"] = TRISTATE_FRIDAY_MISSED_PICKUP_RATE
        roll = self.rng.random()
        for case_type, rate in rates.items():
            if roll < rate:
                return case_type
            roll -= rate
        return None

    def delivered_normally(self, order: dict, fleet: bool, created: datetime, delivered: datetime) -> None:
        if fleet:
            out = max(delivered - timedelta(minutes=self.rng.randint(40, 180)), created + timedelta(minutes=30))
            self.event(order["id"], "driver_app", "out_for_delivery", out)
            self.event(order["id"], "driver_app", "delivered", delivered)
        else:
            picked = created + timedelta(minutes=self.rng.randint(60, 180))
            self.event(order["id"], "carrier_portal", "picked_up", min(picked, delivered - timedelta(minutes=30)))
            self.event(order["id"], "carrier_portal", "delivered", delivered)

    def history_case(self, order: dict, case_type: str, fleet: bool, created: datetime, promised: datetime,
                     delivered: datetime, day: date) -> None:
        rng = self.rng
        oid = order["id"]
        source = "driver_app" if fleet else "carrier_portal"
        driver_scored = None
        tickets_first = []  # a ticket that opened the case

        # 1. What happened, and who noticed.
        if case_type == "customer_damage":
            self.delivered_normally(order, fleet, created, delivered)
            case_type, detected_by = "damaged", RULE_CUSTOMER_TICKET
            detected = delivered + timedelta(minutes=rng.randint(60, 300))
            tickets_first = [(self.pick_ticket("damaged"), detected, rng.choice(data.CUSTOMER_SERVICE))]
        elif case_type == "delay":
            detected_by = RULE_PAST_PROMISED_BY if fleet else RULE_CARRIER_EVENT
            if fleet:
                self.event(oid, "driver_app", "out_for_delivery", delivered - timedelta(minutes=90))
                detected = promised
            else:
                self.event(oid, "carrier_portal", "picked_up", created + timedelta(minutes=rng.randint(60, 180)))
                detected = promised - timedelta(minutes=rng.randint(60, 180))
                self.event(oid, "carrier_portal", "delay_reported", detected,
                           rng.choice(["Truck breakdown", "Missed linehaul", "Weather on the route", "Short on drivers"]))
        elif case_type == "missed_pickup":
            detected_by = RULE_CARRIER_EVENT
            if day.weekday() == FRIDAY:
                detected = self.local(day, 13) + timedelta(minutes=rng.randint(0, 210))
            else:
                detected = created + timedelta(minutes=rng.randint(90, 240))
            self.event(oid, "carrier_portal", "pickup_missed", detected,
                       rng.choice(["Dock closed at arrival", "No pallet ready", "Driver ran out of time"]))
        elif case_type == "damaged" and not fleet:
            detected_by = RULE_CARRIER_EVENT
            self.event(oid, "carrier_portal", "picked_up", created + timedelta(minutes=rng.randint(60, 180)))
            detected = delivered
            self.event(oid, "carrier_portal", "damaged", detected,
                       rng.choice(["Carton crushed", "Water damage", "Contents broken", "Forklift damage"]))
            self.event(oid, "carrier_portal", "delivered", detected, "Signed for with damage noted")
        else:  # a fleet driver reported Not delivered
            detected_by = RULE_DRIVER_REPORT
            reason = REASON_FOR_TYPE[case_type]
            detected = delivered
            if rng.random() < DRIVER_TEXT_CHANCE:
                driver_scored = rng.choice([n for n in data.DRIVER_NOTES if n["reason"] == reason])
            self.event(oid, "driver_app", "out_for_delivery", detected - timedelta(minutes=rng.randint(40, 180)))
            self.event(oid, "driver_app", "not_delivered", detected,
                       driver_scored["text"] if driver_scored else REASON_LABELS[reason])

        # 2. How it was resolved.
        customer = CUSTOMERS[order["customer_id"]]
        key = customer["segment"] == "key_account"
        low, high = RESOLVE_HOURS[case_type]
        hours = rng.uniform(low, high) * (0.6 if key else 1.0)
        owner = self.pick_weighted(data.DISPATCHERS, [4, 3, 3])
        assigned = detected + timedelta(minutes=rng.randint(5, 30) if key else rng.randint(5, 90))
        # Leave the last few hours to the hand-written cases resolved today.
        end = self.cap(detected + timedelta(hours=hours), margin_min=rng.randint(180, 300))
        end = max(end, assigned + timedelta(minutes=30))
        span = end - assigned

        def at(fraction: float) -> datetime:
            return assigned + span * fraction

        work, outcome, waiting_on = self.plan_resolution(case_type, fleet)
        actions = [(assigned, owner, "assigned", f"Assigned to {self.staff_name(owner)}", "in_progress")]
        steps = len(work) + (2 if waiting_on else 0)
        fractions = [(i + 1) / (steps + 1) for i in range(steps)]
        for action_type in work[:1]:
            actions.append((at(fractions.pop(0)), owner, action_type, rng.choice(data.WORK_NOTES[action_type]), None))
        if waiting_on:
            actions.append((at(fractions.pop(0)), owner, "status_changed", f"Waiting on {waiting_on}.", "waiting"))
            back = "Customer called back." if waiting_on == "customer" else "Carrier replied."
            actions.append((at(fractions.pop(0)), owner, "status_changed", back, "in_progress"))
        for action_type in work[1:]:
            actions.append((at(fractions.pop(0)), owner, action_type, rng.choice(data.WORK_NOTES[action_type]), None))

        # What the order went through after the problem.
        if case_type in ("delay", "missed_pickup"):
            if case_type == "missed_pickup":
                self.event(oid, "carrier_portal", "picked_up", at(0.3))
            arrived = at(0.85)
            self.event(oid, source, "delivered", arrived)
            late = max(0, round((arrived - promised).total_seconds() / 60))
            note = f"Delivered at {arrived.astimezone(LOCAL):%-I:%M %p}" + (f" ({late} min late)" if late else "")
            actions.append((arrived, None, "event_added", note, None))
        elif outcome in ("redelivered", "address_corrected", "no_action_needed") and case_type != "damaged":
            self.event(oid, "driver_app", "out_for_delivery", at(0.7))
            self.event(oid, "driver_app", "delivered", at(0.9))
        elif outcome == "returned_to_sender":
            self.event(oid, "system", "returned_to_sender", at(0.95))
        elif outcome == "reshipped":
            reship_at = next(a[0] for a in actions if a[2] == "requested_reship")
            self.event(oid, "system", "reshipped", reship_at, "Replacement shipped")
        actions.append((end, owner, "status_changed", f"Resolved: {outcome.replace('_', ' ')}", "resolved"))

        # 3. Tickets and customer updates.
        tickets = list(tickets_first)
        if not tickets and rng.random() < TICKET_CHANCE[case_type]:
            tickets.append((self.pick_ticket(TICKET_CATEGORY[case_type]), min(detected + timedelta(minutes=rng.randint(20, 180)), at(0.5)),
                            rng.choice(data.CUSTOMER_SERVICE)))
        messages = [(at(0.4), owner)] if rng.random() < (0.8 if key else 0.55) else []

        self.add_case(order, case_type, detected_by, detected, driver_scored, tickets, actions,
                      "resolved", owner, None, outcome, end, messages)

    def plan_resolution(self, case_type: str, fleet: bool) -> tuple[list[str], str, str | None]:
        """(work actions in order, outcome, waiting on whom or None)."""
        rng = self.rng
        if case_type == "delay":
            work = ["contacted_driver" if fleet else "contacted_carrier"]
            if rng.random() < 0.15:
                return work + ["issued_credit"], "credited", None
            return work, "delivered_late", ("carrier" if not fleet and rng.random() < 0.3 else None)
        if case_type == "missed_pickup":
            return ["contacted_carrier"], "delivered_late", ("carrier" if rng.random() < 0.6 else None)
        if case_type == "failed_attempt":
            waiting = "customer" if rng.random() < 0.4 else None
            if rng.random() < 0.85:
                return ["called_customer", "scheduled_redelivery"], "redelivered", waiting
            return ["called_customer"], "returned_to_sender", waiting
        if case_type == "wrong_address":
            waiting = "customer" if rng.random() < 0.3 else None
            if rng.random() < 0.8:
                return ["called_customer", "confirmed_address"], "address_corrected", waiting
            return ["called_customer"], "returned_to_sender", waiting
        if case_type == "damaged":
            first = "contacted_carrier" if not fleet else "contacted_driver"
            if rng.random() < 0.7:
                return [first, "requested_reship"], "reshipped", None
            return [first, "issued_credit"], "credited", None
        if case_type == "refused":
            if rng.random() < 0.7:
                return ["called_customer"], "returned_to_sender", None
            return ["called_customer", "scheduled_redelivery"], "redelivered", None
        # other
        if rng.random() < 0.5:
            return ["contacted_driver", "note"], "no_action_needed", None
        return ["contacted_driver", "scheduled_redelivery"], "redelivered", None

    def pick_ticket(self, category: str) -> dict:
        return self.rng.choice([t for t in data.TICKET_TEXTS if t["category"] == category])

    @staticmethod
    def staff_name(key: str) -> str:
        return next(s["name"] for s in data.STAFF if s["key"] == key)

    # --- the cases open right now -------------------------------------------------

    def recent(self) -> None:
        for spec in data.RECENT_CASES:
            self.recent_case(spec)

    def recent_case(self, spec: dict) -> None:
        def ago(hours: float) -> datetime:
            return self.now - timedelta(hours=hours)

        route = ROUTES[spec["route"]]
        customer = CUSTOMERS[spec["customer_id"]]
        created = ago(spec["created_h"])
        order = self.add_order(route, spec["city"], customer, spec["package"], created,
                               self.now + timedelta(hours=spec["promised_h"]), spec["order_status"], spec["tracking"])
        driver_scored = data.driver_note(spec["driver_note"]) if spec.get("driver_note") else None
        reason = REASON_FOR_TYPE.get(spec["type"])
        for source, event_type, hours, note in spec["events"]:
            if event_type == "not_delivered":
                note = driver_scored["text"] if driver_scored else REASON_LABELS[reason]
            self.event(order["id"], source, event_type, ago(hours), note)
        order["updated_at"] = self.last_event[order["id"]]
        self.driver_attempts(order, spec, created, reason, driver_scored)
        tickets = [(data.ticket_text(fragment), ago(hours), staff) for fragment, hours, staff in spec.get("tickets", [])]
        actions = [(ago(h), staff, kind, note, status) for h, staff, kind, note, status in spec.get("actions", [])]
        messages = [(ago(h), staff) for h, staff in spec.get("messages", [])]
        resolved = ago(spec["resolved_h"]) if spec.get("resolved_h") is not None else None
        self.add_case(order, spec["type"], spec["detected_by"], ago(spec["detected_h"]), driver_scored, tickets,
                      actions, spec["status"], spec.get("owner"), spec.get("waiting_on"), spec.get("outcome"),
                      resolved, messages)

    def driver_attempts(self, order: dict, spec: dict, created: datetime, reason: str | None,
                        driver_scored: dict | None) -> None:
        """The assignment and delivery rows behind a recent case's driver_app events, as
        services.report_result writes them: each out_for_delivery starts a delivery, and
        the next delivered or not_delivered finishes it (a failed one with the reason for
        the case's type and the driver's words) and ends its assignment. The driver is
        the one who runs the order's route (route_drivers); none, and there are no rows."""
        driver_id = self.route_drivers.get(order["route_id"])
        if driver_id is None:
            return
        free_from = created  # an order is assigned after it arrives, or after its last attempt
        attempt = None
        for source, event_type, hours, _ in spec["events"]:
            if source != "driver_app":
                continue
            at = self.now - timedelta(hours=hours)
            if event_type == "out_for_delivery":
                assigned = min(max(free_from + timedelta(minutes=10), at - timedelta(hours=1)), at)
                assignment = self.add("assigned_orders", order_id=order["id"], driver_id=driver_id,
                                      assigned_at=to_iso(assigned), assigned_by="auto", is_active=0)
                attempt = self.add("deliveries", assigned_order_id=assignment["id"], order_id=order["id"],
                                   driver_id=driver_id, started_at=to_iso(at), finished_at=None, outcome=None,
                                   failure_reason=None, reason_code=None)
            elif event_type in ("delivered", "not_delivered") and attempt is not None:
                failed = event_type == "not_delivered"
                attempt.update(finished_at=to_iso(at), outcome="failed" if failed else "success",
                               failure_reason=driver_scored["text"] if failed and driver_scored else None,
                               reason_code=reason if failed else None)
                free_from, attempt = at, None
        assert attempt is None, f"{spec['tracking']}: a delivery is left open"

    def in_transit(self) -> None:
        """Contract-carrier orders on their way with nothing wrong yet (pending, no case)."""
        for spec in data.IN_TRANSIT_ORDERS:
            created = self.now - timedelta(hours=spec["created_h"])
            order = self.add_order(ROUTES[spec["route"]], spec["city"], CUSTOMERS[spec["customer_id"]], spec["package"],
                                   created, self.now + timedelta(hours=spec["promised_h"]), "pending", spec["tracking"])
            for source, event_type, hours, note in spec["events"]:
                self.event(order["id"], source, event_type, self.now - timedelta(hours=hours), note)
            order["updated_at"] = self.last_event[order["id"]]

    # --- carrier files ------------------------------------------------------------

    def import_batches(self) -> None:
        """Carrier portal events arrive in one CSV per carrier per day, imported by the manager."""
        carrier_of_order = {o["id"]: ROUTES_BY_ID[o["route_id"]]["carrier_id"] for o in self.rows["orders"]}
        groups: dict[tuple[int, date], list[dict]] = {}
        for event in self.rows["shipment_events"]:
            if event["source"] == "carrier_portal":
                day = datetime.fromisoformat(event["occurred_at"].replace("Z", "+00:00")).astimezone(LOCAL).date()
                groups.setdefault((carrier_of_order[event["order_id"]], day), []).append(event)
        for (carrier_id, day), events in sorted(groups.items(), key=lambda g: (g[0][1], g[0][0])):
            latest = max(datetime.fromisoformat(e["occurred_at"].replace("Z", "+00:00")) for e in events)
            evening = self.local(day, 19)
            created = evening if latest < evening <= self.now else min(latest + timedelta(minutes=10), self.now)
            slug = CARRIERS[carrier_id]["name"].lower().replace(" ", "-")
            batch_id = self.add(
                "import_batches", staff_id=self.staff["jamal"], filename=f"{slug}-{day.isoformat()}.csv",
                rows_ok=len(events), rows_failed=1 if self.rng.random() < 0.15 else 0, created_at=to_iso(created),
            )["id"]
            for event in events:
                event["imported_batch_id"] = batch_id


ROUTES_BY_ID = {r["id"]: r for r in data.ROUTES}


def build(now: datetime, staff_ids: dict[str, int], taken_tracking: set[str] = frozenset(),
          route_drivers: dict[int, int] | None = None) -> dict[str, list[dict]]:
    """Every seeded row except people and the 20 live demo orders.

    staff_ids maps the keys in seed_data.STAFF to database ids. route_drivers maps
    each fleet route's id to the driver who runs it (services.demo_route_drivers);
    without it the recent cases have no assignment or delivery rows. Ids start at
    1, so this goes into a database with no orders.
    """
    builder = _Builder(now.astimezone(timezone.utc).replace(microsecond=0), staff_ids, taken_tracking,
                       route_drivers or {})
    builder.history()
    builder.recent()
    builder.in_transit()
    builder.import_batches()
    return builder.rows
