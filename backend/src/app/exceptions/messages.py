"""Customer updates (FR-5): a draft from a template, edited by a person, then "sent".

Templates, not a language model: every draft is a fixed text with a few blanks,
and the blanks are filled only from the case itself:

- the customer's name, as a salutation ("Hi Joanna," for a person, "Hello
  Garden State Hardware team," for a business)
- the order's tracking number
- the case type, status, who it waits on, and its outcome (they pick the template)
- the next step, and the delivery deadline as an ETA when it is still ahead
- the owner's first name, in the sign-off ("— Dana, RouteWise Distribution")

So an update can't promise something the case doesn't say: that is the
"updates match the case data" success metric.

Template keys (TEMPLATES lists them all):

    <type>.open                       nobody owns the case yet
    <type>.in_progress
    <type>.waiting.customer           asks the customer for what the case waits on
    <type>.waiting.carrier
    <type>.delivered                  not resolved yet, but the goods have arrived
                                      (every type but damaged: damaged goods arriving
                                      is the problem, not the end of it)
    <type>.resolved.<outcome>         one per outcome; most share a text, a few
                                      types have their own (RESOLVED_BY_TYPE)

Sending (POST /api/exceptions/{id}/messages) saves the edited text in
customer_messages, logs `message_sent` and bumps the version, in one batch that
starts with the version guard. Nothing actually goes out. A draft built from an
older version is refused with the usual 409, and the person regenerates it.
"""

import re
import string
from datetime import datetime, timedelta

from app import repo
from app.db import Database, Stmt, to_iso
from app.exceptions import workspace
from app.exceptions.constants import IN_TRANSIT, OUTCOMES, TYPES
from app.exceptions.recommend import logged
from app.local_time import clock, parse_iso, to_eastern
from app.services import NotFoundError

COMPANY = "RouteWise Distribution"
MAX_LENGTH = 1000  # a sent update's body, after the person's edits
SENT_NOTE = "Customer update sent"

# --- Salutations ---------------------------------------------------------------------------------

# A name with one of these words (or an "&") is a business. Key accounts are always businesses.
BUSINESS_WORDS = {
    "associates", "bakery", "bank", "brewing", "center", "centre", "clinic", "co", "company", "corp",
    "corporation", "dental", "distribution", "florist", "foods", "group", "hardware", "hospital", "inc",
    "lab", "labs", "llc", "ltd", "market", "partners", "pharmacy", "parts", "restaurant", "roasters",
    "school", "services", "shop", "store", "studio", "supplies", "supply", "university",
}
TITLES = {"mr": "Mr.", "mrs": "Mrs.", "ms": "Ms.", "miss": "Miss", "mx": "Mx.", "dr": "Dr.", "prof": "Prof."}
DOCTOR_SUFFIXES = {"dds", "dmd", "md", "dvm", "phd"}  # "Heather Vaughn DDS" -> "Dr. Vaughn"
OTHER_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "esq", "cpa", "rn"}


def _word(token: str) -> str:
    return re.sub(r"[^a-z]", "", token.lower())


def customer_kind(name: str | None, segment: str | None) -> str | None:
    """"person" or "business" (None: the order has no customer name)."""
    if not name or not name.strip():
        return None
    if segment == "key_account" or "&" in name:
        return "business"
    return "business" if any(_word(t) in BUSINESS_WORDS for t in name.split()) else "person"


def salutation(name: str | None, segment: str | None) -> str:
    """'Hi Joanna,' / 'Hi Mr. Brown,' / 'Hi Dr. Vaughn,' / 'Hello Garden State Hardware team,' / 'Hello,'.

    People are greeted by first name: the data has no titles or genders to go on,
    so we don't guess. A title or a doctor's suffix in the name is used as given.
    """
    kind = customer_kind(name, segment)
    if kind is None:
        return "Hello,"
    if kind == "business":
        return f"Hello {name.strip()} team,"
    tokens = name.split()
    title = TITLES.get(_word(tokens[0])) if len(tokens) > 1 else None
    if title:
        tokens = tokens[1:]
    while len(tokens) > 1 and _word(tokens[-1]) in DOCTOR_SUFFIXES | OTHER_SUFFIXES:
        if _word(tokens[-1]) in DOCTOR_SUFFIXES:
            title = "Dr."
        tokens = tokens[:-1]
    if title:
        return f"Hi {title} {tokens[-1]},"
    return f"Hi {tokens[0]},"


def first_name(name: str | None) -> str | None:
    return name.split()[0] if name and name.strip() else None


def eta_phrase(promised_by: datetime, now: datetime) -> str:
    """'by 5:00 PM today' / 'by 5:00 PM tomorrow' / 'by 5:00 PM on Friday, Dec 4' (Eastern)."""
    day, today = to_eastern(promised_by).date(), to_eastern(now).date()
    if day == today:
        when = "today"
    elif day == today + timedelta(days=1):
        when = "tomorrow"
    else:
        local = to_eastern(promised_by)
        when = f"on {local:%A}, {local:%b} {local.day}"
    return f"by {clock(promised_by)} {when}"


# --- The templates -------------------------------------------------------------------------------
#
# Blanks: {greeting} {tracking} {next_step} {sorry}. The sign-off is added after.

# What went wrong, after the greeting. Every unresolved template starts with it.
PROBLEM = {
    "delay": "your order {tracking} is running behind schedule, and we're sorry for the wait.",
    "failed_attempt": "we tried to deliver your order {tracking}, but nobody was available to receive it.",
    "wrong_address": "we couldn't deliver your order {tracking} to the address we have for it.",
    "damaged": "your order {tracking} was damaged on its way to you, and we're sorry.",
    "refused": "your order {tracking} was refused at delivery.",
    "missed_pickup": "the carrier missed the pickup for your order {tracking}, so it's running behind schedule.",
    "other": "there's a problem with the delivery of your order {tracking}.",
}

# Waiting on the customer: what we need from them.
ASK_CUSTOMER = {
    "delay": "Please reply with a time that works for you to receive it, and we'll plan the delivery around it.",
    "failed_attempt": "Please reply with a day and time that suit you, and we'll arrange another delivery.",
    "wrong_address": "Please reply with the correct delivery address, and we'll send it out again.",
    "damaged": "Please reply to let us know whether you'd prefer a replacement or a credit.",
    "refused": ("Please reply to let us know whether you'd like it delivered again;"
                " otherwise we'll return it to the sender."),
    "missed_pickup": "Please reply to confirm someone will be there to receive it once it's on its way.",
    "other": "Please reply with any details that could help us sort it out.",
}

# Waiting on the carrier: what we're waiting for.
ASK_CARRIER = {
    "delay": "We're waiting for an updated delivery time from the carrier and will pass it on as soon as we have it.",
    "failed_attempt": ("We're arranging another attempt with the carrier and will confirm the time"
                       " as soon as we have it."),
    "wrong_address": ("We're working with the carrier to get it to the right address and will confirm"
                      " the new delivery time soon."),
    "damaged": "We're waiting to hear back from the carrier about the damage and will update you as soon as we do.",
    "refused": "We're checking with the carrier and will update you as soon as we hear back.",
    "missed_pickup": ("We're waiting for the carrier to confirm a new pickup time and will update you"
                      " as soon as we hear back."),
    "other": "We're waiting to hear back from the carrier and will update you as soon as we do.",
}

# Resolved cases: what we're sorry about, by type.
SORRY = {
    "delay": "the delay",
    "failed_attempt": "the missed delivery",
    "wrong_address": "the trouble with the address",
    "damaged": "the damaged delivery",
    "refused": "the trouble with this delivery",
    "missed_pickup": "the delay",
    "other": "the trouble with this delivery",
}

RESOLVED = {
    "redelivered": "{greeting} your order {tracking} has now been delivered. Sorry again for {sorry}, and thanks for your patience.",
    "delivered_late": ("{greeting} your order {tracking} has now been delivered. We're sorry it arrived later"
                       " than promised, and thanks for your patience."),
    "address_corrected": ("{greeting} your order {tracking} has now been delivered to the corrected address."
                          " Thanks for your help sorting it out."),
    "reshipped": "{greeting} a replacement for your order {tracking} is on its way to you. Sorry again for {sorry}.",
    "returned_to_sender": ("{greeting} your order {tracking} is being returned to the sender. If you still need it,"
                           " just reply and we'll help you arrange a new delivery."),
    "credited": "{greeting} we've issued a credit for your order {tracking}. Sorry again for {sorry}.",
    "no_action_needed": ("{greeting} we've finished looking into your order {tracking}, and there's nothing more"
                         " you need to do. Thanks for your patience."),
}

RESOLVED_BY_TYPE = {
    ("damaged", "reshipped"): ("{greeting} a replacement for your damaged order {tracking} is on its way to you."
                               " We're sorry the first one didn't arrive in good condition."),
    ("damaged", "credited"): ("{greeting} we've issued a credit for your damaged order {tracking}."
                              " We're sorry it didn't arrive in good condition."),
    ("refused", "returned_to_sender"): ("{greeting} as the delivery was refused, your order {tracking} is being"
                                        " returned to the sender. If that was a mistake, just reply and we'll help"
                                        " you arrange a new delivery."),
    ("wrong_address", "returned_to_sender"): ("{greeting} as we couldn't confirm a delivery address, your order"
                                              " {tracking} is being returned to the sender. If you still need it,"
                                              " just reply with the right address and we'll help you arrange"
                                              " a new delivery."),
    ("failed_attempt", "returned_to_sender"): ("{greeting} as we couldn't arrange another delivery, your order"
                                               " {tracking} is being returned to the sender. If you still need it,"
                                               " just reply and we'll help you arrange a new delivery."),
    ("wrong_address", "redelivered"): ("{greeting} your order {tracking} has now been delivered."
                                       " Thanks for your help with the address."),
}

DELIVERED = "{greeting} your order {tracking} has now been delivered. Thanks for bearing with us."


def _build_templates() -> dict[str, str]:
    table: dict[str, str] = {}
    for t in TYPES:
        problem = "{greeting} " + PROBLEM[t]
        # Open: nobody has picked it up yet, so it says we're on it; "other" already does.
        table[f"{t}.open"] = problem + (" {next_step}" if t == "other" else " We're looking into it now. {next_step}")
        table[f"{t}.in_progress"] = problem + " {next_step}"
        table[f"{t}.waiting.customer"] = f"{problem} {ASK_CUSTOMER[t]}"
        table[f"{t}.waiting.carrier"] = f"{problem} {ASK_CARRIER[t]}"
        if t != "damaged":
            table[f"{t}.delivered"] = DELIVERED
        for outcome in OUTCOMES:
            table[f"{t}.resolved.{outcome}"] = RESOLVED_BY_TYPE.get((t, outcome), RESOLVED[outcome])
    return table


TEMPLATES = _build_templates()


# --- The next step -------------------------------------------------------------------------------


def next_step(case: dict, now: datetime) -> tuple[str, str | None]:
    """(sentence, eta used or None) for an open or in-progress case, from its order and history.

    The ETA is the order's delivery deadline, used only while the goods are on their
    way and the deadline is still ahead: the case has no other delivery time to give.
    """
    case_type = case["type"]
    history = logged(case)
    moving = case.get("order_status") in IN_TRANSIT
    promised = parse_iso(case["promised_by"]) if case.get("promised_by") else None
    eta = promised if moving and promised and promised > now else None
    when = eta_phrase(eta, now) if eta else None
    eta_iso = to_iso(eta) if eta else None

    if "scheduled_redelivery" in history and moving:
        where = " to the corrected address" if case_type == "wrong_address" else ""
        if when:
            return f"We've scheduled another delivery{where} and expect to have it with you {when}.", eta_iso
        return f"We've scheduled another delivery{where} and will confirm the time once it's on its way.", None

    if case_type == "delay":
        if when:
            return f"We're working to get it to you {when} and will tell you straight away if that changes.", eta_iso
        return "We'll send you a new delivery time as soon as we have it.", None
    if case_type == "failed_attempt":
        if case.get("order_status") == "under-review":
            return "Please reply with a day and time that suit you, and we'll arrange another delivery.", None
        return "We'll be in touch shortly to arrange another delivery.", None
    if case_type == "wrong_address":
        if "confirmed_address" in history:
            return "Thanks for confirming your address. We'll send your order out again shortly.", None
        return "Please reply with the correct delivery address, and we'll send it out again.", None
    if case_type == "damaged":
        if "requested_reship" in history:
            return "We've arranged a replacement and will send you its delivery time shortly.", None
        return "We're arranging a replacement and will confirm the details shortly.", None
    if case_type == "refused":
        return ("Please let us know if this was a mistake and you'd like it delivered again;"
                " otherwise we'll return it to the sender."), None
    if case_type == "missed_pickup":
        if when:
            return f"We're rebooking the pickup with the carrier and still aim to deliver it {when}.", eta_iso
        return "We're rebooking the pickup with the carrier and will confirm the new delivery time.", None
    return "We're looking into it and will update you as soon as we know more.", None


# --- Drafting ------------------------------------------------------------------------------------


def template_key(case: dict) -> str:
    case_type, status = case["type"], case["status"]
    if status == "resolved":
        return f"{case_type}.resolved.{case['outcome']}"
    if case_type != "damaged" and case.get("order_status") == "completed" and case.get("delivered_at"):
        return f"{case_type}.delivered"
    if status == "waiting":
        return f"{case_type}.waiting.{case['waiting_on']}"
    return f"{case_type}.{status}"


def _blanks(template: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(template) if name}


def compose(case: dict, now: datetime) -> dict:
    """The draft for a case row (repo.get_case): {template_key, body, fields}.

    `fields` is everything the text was built from, with None for what this
    template didn't use (no ETA, no owner yet...).
    """
    key = template_key(case)
    template = TEMPLATES[key]
    blanks = _blanks(template)
    step, eta = next_step(case, now) if "next_step" in blanks else (None, None)
    greeting = salutation(case.get("customer_name"), case.get("segment"))
    owner = first_name(case.get("owner_name"))
    text = template.format(greeting=greeting, tracking=case["tracking_number"], next_step=step,
                           sorry=SORRY[case["type"]])
    signoff = f"{owner}, {COMPANY}" if owner else COMPANY
    return {
        "template_key": key,
        "body": f"{text} — {signoff}",
        "fields": {
            "customer_name": case.get("customer_name"),
            "customer_kind": customer_kind(case.get("customer_name"), case.get("segment")),
            "salutation": greeting,
            "tracking_number": case["tracking_number"],
            "type": case["type"],
            "status": case["status"],
            "waiting_on": case.get("waiting_on") if case["status"] == "waiting" else None,
            "outcome": case.get("outcome") if case["status"] == "resolved" else None,
            "next_step": step,
            "eta": eta,
            "owner_first_name": owner,
        },
    }


async def draft(db: Database, exception_id: int, now: datetime) -> dict:
    """GET /api/exceptions/{id}/draft: the draft for the case as it is now, and the
    version it was built from (send it back with the edited text)."""
    case = await repo.get_case(db, exception_id)
    if case is None:
        raise NotFoundError(f"case {exception_id} not found")
    return {
        "exception_id": exception_id,
        "version": case["version"],
        **compose(case, now),
        "max_length": MAX_LENGTH,
        "generated_at": to_iso(now),
    }


# --- Sending -------------------------------------------------------------------------------------


def insert_message(exception_id: int, staff_id: int, body: str, now: str) -> Stmt:
    return Stmt("INSERT INTO customer_messages (exception_id, staff_id, body, created_at) VALUES (?, ?, ?, ?)",
                (exception_id, staff_id, body, now))


async def send(db: Database, exception_id: int, user, body: str, version: int, now: datetime) -> dict:
    """Log an update as sent (nothing goes out). Any staff role, on a case in any
    status (a resolved case's closing update is the usual one).

    One batch: the version guard, the message, the version bump, the
    `message_sent` history line. A stale version is a VersionConflict (409) and
    nothing is written. Returns the saved message.
    """
    case = await repo.get_case_row(db, exception_id)
    if case is None:
        raise NotFoundError(f"case {exception_id} not found")
    if case["version"] != version:
        raise await workspace.version_conflict(db, case, version, user, now)
    stamp = to_iso(now)
    results = await workspace._write(db, case, user, now, [
        insert_message(exception_id, user.id, body, stamp),
        repo.update_case(exception_id, stamp),
        repo.add_case_action(exception_id, user.id, "message_sent", SENT_NOTE, stamp),
    ])
    return {
        "id": results[1].last_row_id,
        "exception_id": exception_id,
        "body": body,
        "created_at": stamp,
        "staff": {"id": user.id, "name": user.name},
    }
