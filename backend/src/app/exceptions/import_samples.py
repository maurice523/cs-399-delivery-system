"""The two sample CSV files for the import, written against tracking numbers the
seed fixes by hand (seed_data.RECENT_CASES and IN_TRANSIT_ORDERS) and the live
demo orders (demo_orders.py), so they work after any Reset Seed Data.

Times are minutes before now, so a sample is always recent. They come two ways:
- GET /api/import/samples/{good|broken}: rendered at the moment of the request.
- backend/samples/events_good.csv and events_broken.csv: rendered once, by

      uv run python -m app.exceptions.import_samples   # from backend/src

  Their times are fixed, which the import accepts for a year (imports.MAX_AGE),
  but the events then sit a while before the orders were placed. Prefer the
  endpoint for a demo.

On a freshly seeded database the good file imports all 9 rows: 6 carrier events
and 3 tickets, opening 4 cases (TRK-TUXK3S damaged, TRK-R6QKJB delay,
TRK-XVRTS7 missed pickup, TRK-U6DX7M wrong address), updating 2 open ones
(TRK-VSDS2V, TRK-9739SC) and closing 1 contract order as delivered (TRK-JSS44U).
Uploading it again turns every row down as already imported.

The broken file has one good row and one row for each check that turns a row down.
"""

import csv
import io
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.db import to_iso
from app.exceptions.imports import COLUMNS

# (tracking_number, source, event_type, occurred_at, note, ticket_category[, extra cells]).
# occurred_at: minutes before now, or a literal string.
GOOD = [
    ("TRK-TUXK3S", "carrier_portal", "in_transit", 300, "Left the Allentown hub", ""),
    ("TRK-TUXK3S", "carrier_portal", "damaged", 120, "Pallet tipped over in the trailer, two cartons crushed", ""),
    ("TRK-R6QKJB", "carrier_portal", "delay_reported", 150, "Driver out sick, next run tomorrow morning", ""),
    ("TRK-XVRTS7", "carrier_portal", "pickup_missed", 200, "Dock closed at arrival", ""),
    ("TRK-JSS44U", "carrier_portal", "delivered", 60, "Signed for by the front desk", ""),
    ("TRK-VSDS2V", "carrier_portal", "delay_reported", 90, "New ETA Friday by noon", ""),
    ("TRK-R6QKJB", "cs_ticket", "customer_complaint", 45,
     "These are medical supplies for our clinic and we needed them today. Nobody told us about a delay.", "delay"),
    ("TRK-9739SC", "cs_ticket", "customer_complaint", 30,
     "Fourth call today. If the parts aren't here by 3 we're cancelling the account.", "delay"),
    ("TRK-U6DX7M", "cs_ticket", "customer_contact", 20,
     "The house number on my order is wrong: it's 4806 Evan Viaduct, not 4608. Please fix it before the driver comes.",
     "wrong_address"),
]

# Each row's expected error code (None: imported), in file order. Line = index + 2.
BROKEN = [
    (("TRK-000000", "carrier_portal", "delay_reported", 80, "Truck breakdown", ""), "unknown_tracking_number"),
    (("TRK-TUXK3S", "email", "delay_reported", 80, "Truck breakdown", ""), "unknown_source"),
    (("TRK-TUXK3S", "carrier_portal", "lost_in_space", 80, "", ""), "unknown_event_type"),
    (("TRK-TUXK3S", "carrier_portal", "in_transit", "yesterday afternoon", "", ""), "bad_date"),
    (("TRK-TUXK3S", "carrier_portal", "in_transit", "2099-01-01T09:00:00Z", "", ""), "future_date"),
    (("TRK-9739SC", "cs_ticket", "customer_complaint", 30, "Where is my order?", ""), "missing_category"),
    (("TRK-9739SC", "cs_ticket", "customer_complaint", 25, "", "delay"), "missing_text"),
    (("TRK-9739SC", "cs_ticket", "customer_complaint", 20, "I want my money back", "refund"), "unknown_category"),
    (("TRK-NT5BFX", "carrier_portal", "delay_reported", 60, "Truck breakdown", ""), "fleet_order"),
    (("TRK-XVRTS7", "carrier_portal", "pickup_missed", 50, "Dock closed", "delay"), "category_not_allowed"),
    (("TRK-R6QKJB", "carrier_portal", "in_transit", 100, "Through the Bellmawr hub", ""), None),
    (("TRK-R6QKJB", "carrier_portal", "in_transit", 100, "Through the Bellmawr hub", ""), "duplicate_in_file"),
    (("", "carrier_portal", "in_transit", 40, "", ""), "missing_tracking_number"),
    (("TRK-XVRTS7", "carrier_portal", "picked_up", 40, "Picked up", "", "extra"), "wrong_columns"),
]

SAMPLES = {"good": GOOD, "broken": [row for row, _ in BROKEN]}
FILENAMES = {"good": "events_good.csv", "broken": "events_broken.csv"}
SAMPLES_DIR = Path(__file__).resolve().parents[3] / "samples"  # backend/samples


def render(name: str, now: datetime) -> str:
    """The sample `name` ("good" or "broken") as CSV text, its times counted back from `now`."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(COLUMNS)
    for row in SAMPLES[name]:
        cells = list(row)
        if isinstance(cells[3], int):
            cells[3] = to_iso(now - timedelta(minutes=cells[3]))
        writer.writerow(cells)
    return out.getvalue()


def main() -> None:
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    SAMPLES_DIR.mkdir(exist_ok=True)
    for name, filename in FILENAMES.items():
        (SAMPLES_DIR / filename).write_text(render(name, now))
        print(f"Wrote {SAMPLES_DIR / filename}")


if __name__ == "__main__":
    main()
