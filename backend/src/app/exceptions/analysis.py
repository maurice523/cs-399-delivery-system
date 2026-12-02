"""Running the sentiment model on a case's words, and storing what it said.

Always after the batch that stored the words has committed, never inside it:
a driver's report or a ticket is saved first, then scored. The model's answer
fills only sentiment columns (repo: set_driver_sentiment, set_ticket_sentiment,
refresh_cs_sentiment), with no version bump and no history line, so it never
causes a 409 on someone's open case page. A failure (timeout, error status,
malformed reply) marks the analysis `failed`, which the case page shows as
"not analyzed" with a retry (analyze_case, POST /api/exceptions/{id}/analyze).

With sentiment off (no SENTIMENT_URL) nothing here calls anything, and the
statuses stay `none`.
"""

import json

from app import repo, sentiment
from app.db import Database


class SentimentOff(Exception):
    """A retry was asked for, but SENTIMENT_URL isn't set (503)."""


def _scores_json(result: sentiment.Result) -> str:
    return json.dumps(result.scores, sort_keys=True)


async def score_driver_text(db: Database, exception_id: int, text: str) -> str | None:
    """Score the driver's words on a case. Returns the status written ("analyzed" or
    "failed"), or None when sentiment is off.

    Both writes match only while the case still holds `text`: if a newer report
    replaced it while the model was thinking, this result is dropped.
    """
    if not sentiment.enabled():
        return None
    result = await sentiment.analyze(text)
    if result is None:
        await db.run(*_args(repo.driver_sentiment_failed(exception_id, text)))
        return "failed"
    await db.run(*_args(repo.set_driver_sentiment(exception_id, text, result.negativity, result.label,
                                                  _scores_json(result))))
    return "analyzed"


async def score_ticket(db: Database, ticket_id: int, text: str | None = None) -> str | None:
    """Score one ticket, then let its case keep the most negative ticket. Returns the
    ticket's new status, or None when sentiment is off (or the ticket is gone)."""
    if not sentiment.enabled():
        return None
    ticket = await repo.get_ticket(db, ticket_id)
    if ticket is None:
        return None
    result = await sentiment.analyze(text or ticket["customer_text"])
    if result is None:
        change, status = repo.ticket_sentiment_failed(ticket_id), "failed"
    else:
        change = repo.set_ticket_sentiment(ticket_id, result.negativity, result.label, _scores_json(result))
        status = "analyzed"
    await db.batch([change, repo.refresh_cs_sentiment(ticket["exception_id"])])
    return status


async def after_driver_report(db: Database, order_id: int, text: str | None) -> None:
    """Background job after a Not delivered report: score the driver's words on the
    order's open case, if they are still the case's words and not scored yet."""
    text = (text or "").strip()
    if not text or not sentiment.enabled():
        return
    case = await repo.open_case_for_order(db, order_id)
    if case is None or case["driver_text"] != text or case["driver_sentiment_status"] == "analyzed":
        return
    await score_driver_text(db, case["id"], text)


async def needs_analysis(db: Database, case: dict) -> bool:
    """Whether the case has words the model hasn't scored (failed, or never sent)."""
    if case["driver_text"] and case["driver_sentiment_status"] != "analyzed":
        return True
    return bool(await repo.tickets_to_analyze(db, case["id"]))


async def analyze_case(db: Database, case: dict) -> dict:
    """The "Analyze again" button: score everything on the case not analyzed yet,
    the driver's words and each such ticket. Returns {driver, tickets} with the
    statuses written. Failures are stored as failed again; nothing raises."""
    if not sentiment.enabled():
        raise SentimentOff("Sentiment analysis is turned off (SENTIMENT_URL isn't set)")
    done: dict = {"driver": None, "tickets": {}}
    if case["driver_text"] and case["driver_sentiment_status"] != "analyzed":
        done["driver"] = await score_driver_text(db, case["id"], case["driver_text"])
    for ticket in await repo.tickets_to_analyze(db, case["id"]):
        done["tickets"][ticket["id"]] = await score_ticket(db, ticket["id"], ticket["customer_text"])
    return done


def _args(stmt):
    return stmt.sql, stmt.params
