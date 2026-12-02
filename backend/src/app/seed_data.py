"""Fixed data for the exception-management seed: places, people and the words
drivers and customers write. seed_history.py turns it into 30 days of history.

Plain Python data (no Faker), so the Cloudflare Worker can reset the demo too.

The sentiment values of DRIVER_NOTES and TICKET_TEXTS are real: they were made
once by running the shipped model (cardiff) from sentiment-service/ on each text,
so seeding never calls the service.
"""

# --- Places --------------------------------------------------------------------

FLEET = "RouteWise Fleet"

CARRIERS = [
    {"id": 1, "name": FLEET, "kind": "company"},
    {"id": 2, "name": "Keystone Freight", "kind": "contract"},
    {"id": 3, "name": "Tri-State Couriers", "kind": "contract"},
]

# weight: share of the history's orders. cities: (city, share of the route's orders).
ROUTES = [
    {"id": 1, "code": "NJ-7", "state": "NJ", "carrier_id": 1, "weight": 14,
     "cities": [("Elizabeth", 5), ("Newark", 3), ("Jersey City", 2)]},
    {"id": 2, "code": "NJ-3", "state": "NJ", "carrier_id": 1, "weight": 12,
     "cities": [("Edison", 4), ("New Brunswick", 3), ("Trenton", 3)]},
    {"id": 3, "code": "PA-1", "state": "PA", "carrier_id": 1, "weight": 14,
     "cities": [("Philadelphia", 6), ("Norristown", 2), ("King of Prussia", 2)]},
    {"id": 4, "code": "NY-5", "state": "NY", "carrier_id": 1, "weight": 10,
     "cities": [("Yonkers", 4), ("New Rochelle", 3), ("Mount Vernon", 3)]},
    {"id": 5, "code": "PA-3", "state": "PA", "carrier_id": 2, "weight": 16,
     "cities": [("Allentown", 5), ("Bethlehem", 3), ("Easton", 2)]},
    {"id": 6, "code": "DE-1", "state": "DE", "carrier_id": 2, "weight": 9,
     "cities": [("Wilmington", 6), ("Dover", 2), ("Middletown", 2)]},
    {"id": 7, "code": "NJ-12", "state": "NJ", "carrier_id": 3, "weight": 12,
     "cities": [("Camden", 4), ("Cherry Hill", 4), ("Voorhees", 2)]},
    {"id": 8, "code": "NY-2", "state": "NY", "carrier_id": 3, "weight": 13,
     "cities": [("Staten Island", 6), ("Brooklyn", 4)]},
]

FLEET_ROUTE_CODES = [r["code"] for r in ROUTES if r["carrier_id"] == 1]

STREETS = [
    "Broad St", "Main St", "Elm St", "Maple Ave", "Park Ave", "Washington St", "Market St", "Chestnut St",
    "Spruce St", "Church St", "Union Ave", "Hamilton Ave", "River Rd", "Lincoln Ave", "Grove St",
    "Franklin St", "Highland Ave", "Center St", "Walnut St", "Prospect St",
]

PACKAGES = [
    ("Bluetooth speaker", 1.5, 9.0), ("Printer ink", 0.5, 3.0), ("Desk lamp", 2.0, 16.0),
    ("Board game", 1.0, 5.0), ("Winter jacket", 1.0, 3.0), ("Laptop", 2.0, 5.0),
    ("Kitchen blender", 3.0, 15.0), ("Books", 2.0, 14.0), ("Yoga mat", 1.0, 2.5),
    ("Coffee beans (2 bags)", 1.0, 6.0), ("Office chair", 12.0, 22.0), ("Auto parts", 4.0, 30.0),
    ("Medical supplies", 2.0, 12.0), ("Paper (10 reams)", 20.0, 25.0), ("Restaurant supplies", 8.0, 35.0),
    ("Dental materials", 1.0, 6.0), ("Pet food", 8.0, 20.0), ("Flower pots", 3.0, 12.0),
]

# --- People --------------------------------------------------------------------

# The manager comes first; their email can be changed when seeding (see seed.py).
STAFF = [
    {"key": "jamal", "name": "Jamal", "email": "jamal@demo.test", "role": "manager", "phone": "+1 609-555-0100"},
    {"key": "dana", "name": "Dana Whitfield", "email": "dana@demo.test", "role": "dispatcher", "phone": "+1 609-555-0101"},
    {"key": "marcus", "name": "Marcus Lee", "email": "marcus@demo.test", "role": "dispatcher", "phone": "+1 609-555-0102"},
    {"key": "priya", "name": "Priya Raman", "email": "priya@demo.test", "role": "dispatcher", "phone": "+1 609-555-0103"},
    {"key": "lena", "name": "Lena Ortiz", "email": "lena@demo.test", "role": "customer_service", "phone": "+1 609-555-0104"},
    {"key": "omar", "name": "Omar Haddad", "email": "omar@demo.test", "role": "customer_service", "phone": "+1 609-555-0105"},
]
DISPATCHERS = ["dana", "marcus", "priya"]
CUSTOMER_SERVICE = ["lena", "omar"]

# Customers 1-20 are the people behind the 20 live demo orders (demo_orders.py), in order.
CUSTOMERS = [
    {"id": 1, "name": "Joanna Hudson", "phone": "+1 918-555-7830", "segment": "occasional"},
    {"id": 2, "name": "Wendy Ray", "phone": "+1 975-555-7181", "segment": "occasional"},
    {"id": 3, "name": "Gregory Wood", "phone": "+1 751-555-0346", "segment": "business"},
    {"id": 4, "name": "Ashley Price", "phone": "+1 517-555-3912", "segment": "occasional"},
    {"id": 5, "name": "Emily Matthews", "phone": "+1 676-555-7373", "segment": "occasional"},
    {"id": 6, "name": "Mr. Chad Brown", "phone": "+1 879-555-0094", "segment": "occasional"},
    {"id": 7, "name": "Cassandra Nguyen", "phone": "+1 731-555-6528", "segment": "occasional"},
    {"id": 8, "name": "Jonathon Harris", "phone": "+1 307-555-4367", "segment": "occasional"},
    {"id": 9, "name": "Colleen Davis", "phone": "+1 898-555-7718", "segment": "occasional"},
    {"id": 10, "name": "Bradley Green", "phone": "+1 809-555-8296", "segment": "business"},
    {"id": 11, "name": "Joseph Hopkins", "phone": "+1 753-555-5520", "segment": "occasional"},
    {"id": 12, "name": "Mary Johnson", "phone": "+1 351-555-8757", "segment": "occasional"},
    {"id": 13, "name": "Robert Owens", "phone": "+1 720-555-3568", "segment": "occasional"},
    {"id": 14, "name": "Rebecca Clayton", "phone": "+1 890-555-5147", "segment": "occasional"},
    {"id": 15, "name": "Jeremy Anderson", "phone": "+1 335-555-5664", "segment": "occasional"},
    {"id": 16, "name": "Lori Vazquez", "phone": "+1 424-555-6807", "segment": "occasional"},
    {"id": 17, "name": "Heather Vaughn DDS", "phone": "+1 809-555-7094", "segment": "business"},
    {"id": 18, "name": "Jacob Mccormick", "phone": "+1 445-555-8034", "segment": "occasional"},
    {"id": 19, "name": "Benjamin Peterson", "phone": "+1 527-555-5852", "segment": "business"},
    {"id": 20, "name": "Tony Lester", "phone": "+1 709-555-1122", "segment": "occasional"},
    {"id": 21, "name": "Garden State Hardware", "phone": "+1 732-555-0141", "segment": "key_account"},
    {"id": 22, "name": "Lehigh Valley Medical Supply", "phone": "+1 610-555-0187", "segment": "key_account"},
    {"id": 23, "name": "Brandywine Office Supply", "phone": "+1 302-555-0123", "segment": "key_account"},
    {"id": 24, "name": "Harbor Point Restaurant Group", "phone": "+1 201-555-0164", "segment": "key_account"},
    {"id": 25, "name": "Metro Dental Lab", "phone": "+1 914-555-0110", "segment": "key_account"},
    {"id": 26, "name": "Delaware Valley Pharmacy", "phone": "+1 215-555-0158", "segment": "key_account"},
    {"id": 27, "name": "Liberty Print Shop", "phone": "+1 973-555-0172", "segment": "business"},
    {"id": 28, "name": "Riverside Florist", "phone": "+1 908-555-0135", "segment": "business"},
    {"id": 29, "name": "Hudson Coffee Roasters", "phone": "+1 718-555-0199", "segment": "business"},
    {"id": 30, "name": "Union Auto Parts", "phone": "+1 914-555-0116", "segment": "business"},
    {"id": 31, "name": "Bayonne Bike Shop", "phone": "+1 201-555-0147", "segment": "business"},
    {"id": 32, "name": "Princeton Tutoring Center", "phone": "+1 609-555-0182", "segment": "business"},
    {"id": 33, "name": "Main Line Pet Supply", "phone": "+1 610-555-0129", "segment": "business"},
    {"id": 34, "name": "Allentown Brewing Co.", "phone": "+1 484-555-0153", "segment": "business"},
    {"id": 35, "name": "Shore Surf & Skate", "phone": "+1 856-555-0168", "segment": "business"},
    {"id": 36, "name": "Camden Community Clinic", "phone": "+1 856-555-0190", "segment": "business"},
    {"id": 37, "name": "Maria Gonzalez", "phone": "+1 267-555-0114", "segment": "occasional"},
    {"id": 38, "name": "Kevin O'Brien", "phone": "+1 908-555-0177", "segment": "occasional"},
    {"id": 39, "name": "Aisha Patel", "phone": "+1 732-555-0106", "segment": "occasional"},
    {"id": 40, "name": "Daniel Kim", "phone": "+1 302-555-0161", "segment": "occasional"},
]

# How often each segment orders, relative to the others.
SEGMENT_ORDER_WEIGHT = {"key_account": 6, "business": 3, "occasional": 1}

DRIVER_NOTES = [
    {"reason": "nobody_home", "text": "Nobody home, left a notice on the door.",
     "negativity": 0.494, "label": "negative", "scores": {"negative": 0.494, "neutral": 0.4789, "positive": 0.0271}},
    {"reason": "nobody_home", "text": "Rang twice and knocked, no answer. Notice left.",
     "negativity": 0.3306, "label": "neutral", "scores": {"negative": 0.3306, "neutral": 0.6439, "positive": 0.0255}},
    {"reason": "nobody_home", "text": "No one answered. Called the number on file, went to voicemail.",
     "negativity": 0.8056, "label": "negative", "scores": {"negative": 0.8056, "neutral": 0.1838, "positive": 0.0107}},
    {"reason": "nobody_home", "text": "Building is locked and the buzzer doesn't work. Couldn't get in.",
     "negativity": 0.886, "label": "negative", "scores": {"negative": 0.886, "neutral": 0.1068, "positive": 0.0072}},
    {"reason": "nobody_home", "text": "Customer not home AGAIN. Third time this week at this address.",
     "negativity": 0.8796, "label": "negative", "scores": {"negative": 0.8796, "neutral": 0.113, "positive": 0.0073}},
    {"reason": "nobody_home", "text": "Waited 10 min, nobody came down. Can't keep doing this, I'm behind on the whole route.",
     "negativity": 0.9165, "label": "negative", "scores": {"negative": 0.9165, "neutral": 0.0752, "positive": 0.0083}},
    {"reason": "wrong_address", "text": "Address doesn't exist. House numbers on the street stop at 400.",
     "negativity": 0.3442, "label": "neutral", "scores": {"negative": 0.3442, "neutral": 0.6188, "positive": 0.037}},
    {"reason": "wrong_address", "text": "Unit number isn't in the building. Office said no one by that name lives here.",
     "negativity": 0.5064, "label": "negative", "scores": {"negative": 0.5064, "neutral": 0.4791, "positive": 0.0144}},
    {"reason": "wrong_address", "text": "This is a vacant lot. Wrong address for sure.",
     "negativity": 0.8961, "label": "negative", "scores": {"negative": 0.8961, "neutral": 0.0969, "positive": 0.007}},
    {"reason": "wrong_address", "text": "Went back and forth on this block for 20 minutes, the address is wrong and the phone is disconnected. Total waste of time.",
     "negativity": 0.9373, "label": "negative", "scores": {"negative": 0.9373, "neutral": 0.0572, "positive": 0.0056}},
    {"reason": "wrong_address", "text": "Business moved out, sign on the door gives a new location across town.",
     "negativity": 0.0364, "label": "neutral", "scores": {"negative": 0.0364, "neutral": 0.8978, "positive": 0.0658}},
    {"reason": "damaged", "text": "Box was crushed on one corner when I loaded it, didn't want to leave it.",
     "negativity": 0.8025, "label": "negative", "scores": {"negative": 0.8025, "neutral": 0.1825, "positive": 0.015}},
    {"reason": "damaged", "text": "Package is soaked through and smells like chemicals. Not leaving this at the door.",
     "negativity": 0.896, "label": "negative", "scores": {"negative": 0.896, "neutral": 0.096, "positive": 0.008}},
    {"reason": "damaged", "text": "Glass rattling inside, something is broken.",
     "negativity": 0.7837, "label": "negative", "scores": {"negative": 0.7837, "neutral": 0.2017, "positive": 0.0146}},
    {"reason": "damaged", "text": "Box split open in the van, contents loose.",
     "negativity": 0.0792, "label": "neutral", "scores": {"negative": 0.0792, "neutral": 0.8944, "positive": 0.0264}},
    {"reason": "refused", "text": "Customer refused it, said they never ordered it.",
     "negativity": 0.7447, "label": "negative", "scores": {"negative": 0.7447, "neutral": 0.2417, "positive": 0.0135}},
    {"reason": "refused", "text": "Refused at the door. Said it came too late and they bought it somewhere else.",
     "negativity": 0.8075, "label": "negative", "scores": {"negative": 0.8075, "neutral": 0.1866, "positive": 0.0059}},
    {"reason": "refused", "text": "Customer yelled at me and slammed the door, refused the package.",
     "negativity": 0.8784, "label": "negative", "scores": {"negative": 0.8784, "neutral": 0.1131, "positive": 0.0084}},
    {"reason": "other", "text": "Big dog loose in the yard and no one answering. I'm not going in there.",
     "negativity": 0.9115, "label": "negative", "scores": {"negative": 0.9115, "neutral": 0.0821, "positive": 0.0064}},
    {"reason": "other", "text": "Road closed for a water main break, can't reach the street.",
     "negativity": 0.6636, "label": "negative", "scores": {"negative": 0.6636, "neutral": 0.3243, "positive": 0.012}},
    {"reason": "other", "text": "Guy at the address was aggressive and followed me back to the van. Left without delivering. Please don't send me back there.",
     "negativity": 0.8978, "label": "negative", "scores": {"negative": 0.8978, "neutral": 0.0961, "positive": 0.0061}},
    {"reason": "other", "text": "Gate code from the order didn't work.",
     "negativity": 0.765, "label": "negative", "scores": {"negative": 0.765, "neutral": 0.2241, "positive": 0.0108}},
]

TICKET_TEXTS = [
    {"category": "delay", "text": "Hi, my order was supposed to arrive today. Can you tell me when it will come?",
     "negativity": 0.0991, "label": "neutral", "scores": {"negative": 0.0991, "neutral": 0.82, "positive": 0.0809}},
    {"category": "delay", "text": "Where is my package? Tracking hasn't changed since yesterday.",
     "negativity": 0.7692, "label": "negative", "scores": {"negative": 0.7692, "neutral": 0.2168, "positive": 0.014}},
    {"category": "delay", "text": "Third time asking, where is my order?? This is unacceptable.",
     "negativity": 0.9215, "label": "negative", "scores": {"negative": 0.9215, "neutral": 0.0718, "positive": 0.0067}},
    {"category": "delay", "text": "We needed these parts for a job this morning. Now my crew is sitting around waiting. Fix this.",
     "negativity": 0.8959, "label": "negative", "scores": {"negative": 0.8959, "neutral": 0.0954, "positive": 0.0086}},
    {"category": "delay", "text": "If this doesn't show up by tomorrow I'm cancelling and taking my business elsewhere.",
     "negativity": 0.9052, "label": "negative", "scores": {"negative": 0.9052, "neutral": 0.0862, "positive": 0.0086}},
    {"category": "delay", "text": "Just checking on the status of my delivery, no rush.",
     "negativity": 0.0316, "label": "neutral", "scores": {"negative": 0.0316, "neutral": 0.7725, "positive": 0.1959}},
    {"category": "delay", "text": "Our warehouse had the pallet ready at 2pm and nobody picked it up. Again.",
     "negativity": 0.9037, "label": "negative", "scores": {"negative": 0.9037, "neutral": 0.0896, "positive": 0.0067}},
    {"category": "failed_attempt", "text": "The driver says nobody was home but I was home ALL DAY. Nobody knocked!!",
     "negativity": 0.4807, "label": "negative", "scores": {"negative": 0.4807, "neutral": 0.4482, "positive": 0.0711}},
    {"category": "failed_attempt", "text": "Got a notice that delivery failed. Can you try again tomorrow after 3pm?",
     "negativity": 0.8185, "label": "negative", "scores": {"negative": 0.8185, "neutral": 0.1741, "positive": 0.0074}},
    {"category": "failed_attempt", "text": "I've now taken two days off work waiting for this. Ridiculous.",
     "negativity": 0.91, "label": "negative", "scores": {"negative": 0.91, "neutral": 0.0811, "positive": 0.0088}},
    {"category": "damaged", "text": "Package arrived with the box crushed and the lamp inside is broken.",
     "negativity": 0.8952, "label": "negative", "scores": {"negative": 0.8952, "neutral": 0.098, "positive": 0.0068}},
    {"category": "damaged", "text": "The speaker I ordered was smashed. Really disappointed, it was a gift.",
     "negativity": 0.9149, "label": "negative", "scores": {"negative": 0.9149, "neutral": 0.0745, "positive": 0.0106}},
    {"category": "damaged", "text": "Second damaged delivery this month. Your carrier clearly doesn't care. I want a refund and an explanation.",
     "negativity": 0.9379, "label": "negative", "scores": {"negative": 0.9379, "neutral": 0.057, "positive": 0.0051}},
    {"category": "damaged", "text": "Two of the six boxes were damaged. Please advise on replacement.",
     "negativity": 0.7374, "label": "negative", "scores": {"negative": 0.7374, "neutral": 0.2538, "positive": 0.0088}},
    {"category": "damaged", "text": "Your driver left the package in the rain and it's soaked. What a joke.",
     "negativity": 0.915, "label": "negative", "scores": {"negative": 0.915, "neutral": 0.0781, "positive": 0.0069}},
    {"category": "wrong_address", "text": "I think I gave the wrong apartment number, it should be 4B not 4D. Sorry!",
     "negativity": 0.719, "label": "negative", "scores": {"negative": 0.719, "neutral": 0.2685, "positive": 0.0126}},
    {"category": "wrong_address", "text": "The address on the order is our old office. Please send to 120 Main St instead.",
     "negativity": 0.0739, "label": "neutral", "scores": {"negative": 0.0739, "neutral": 0.9009, "positive": 0.0252}},
    {"category": "other", "text": "Hello, I'd like to change the delivery time if possible.",
     "negativity": 0.0198, "label": "neutral", "scores": {"negative": 0.0198, "neutral": 0.8408, "positive": 0.1394}},
    {"category": "other", "text": "Can someone call me? It's urgent, the medication in the package needs to be refrigerated.",
     "negativity": 0.4865, "label": "negative", "scores": {"negative": 0.4865, "neutral": 0.4596, "positive": 0.0538}},
    {"category": "other", "text": "My husband refused the package by mistake, can you send it again?",
     "negativity": 0.7352, "label": "negative", "scores": {"negative": 0.7352, "neutral": 0.2541, "positive": 0.0107}},
]


def driver_note(fragment: str) -> dict:
    return next(n for n in DRIVER_NOTES if fragment in n["text"])


def ticket_text(fragment: str) -> dict:
    return next(t for t in TICKET_TEXTS if fragment in t["text"])


# --- What people write on a case ------------------------------------------------

WORK_NOTES = {
    "called_customer": [
        "Spoke with the customer; they'll be home tomorrow after 3 PM.",
        "Left a voicemail.",
        "Customer confirmed the details.",
        "No answer, left a message.",
    ],
    "contacted_carrier": [
        "Carrier confirmed it's on tomorrow's first run.",
        "Carrier says the truck broke down; new ETA tomorrow morning.",
        "Asked the carrier for photos of the damage.",
    ],
    "contacted_driver": [
        "Driver will try again at the end of the route.",
        "Driver confirmed what happened at the door.",
    ],
    "scheduled_redelivery": ["Redelivery scheduled for tomorrow."],
    "requested_reship": ["Replacement requested from the warehouse."],
    "confirmed_address": ["Customer gave the correct address; order updated."],
    "issued_credit": ["Credit issued for the order."],
    "note": ["Reviewed the timeline; nothing else needed."],
}

# A customer update for each case type ({name}, {tracking} and {owner} are filled in).
MESSAGE_BODIES = {
    "delay": "Hi {name}, your order {tracking} is running late. We're on it and will send you a new delivery time today. — {owner}, RouteWise Distribution",
    "failed_attempt": "Hi {name}, we missed you when we tried to deliver {tracking}. We've scheduled another attempt; reply if a different time suits you better. — {owner}, RouteWise Distribution",
    "wrong_address": "Hi {name}, we couldn't deliver {tracking} to the address on the order. Please confirm the right address and we'll send it out again. — {owner}, RouteWise Distribution",
    "damaged": "Hi {name}, your order {tracking} was damaged on the way and we're sorry. We've arranged a replacement and will confirm its delivery time. — {owner}, RouteWise Distribution",
    "refused": "Hi {name}, order {tracking} was refused at delivery. Let us know if that was a mistake and we'll send it again. — {owner}, RouteWise Distribution",
    "missed_pickup": "Hi {name}, the carrier missed the pickup for {tracking}. It's booked for the next run and we'll confirm the new delivery time. — {owner}, RouteWise Distribution",
    "other": "Hi {name}, there's a problem with the delivery of {tracking}. We're looking into it and will update you shortly. — {owner}, RouteWise Distribution",
}

# --- The cases open right now ---------------------------------------------------
#
# Hand-written so the queue looks real on first load: a spread of types, owners,
# statuses and scores. Times are hours before now ("_h"); promised_h is hours
# from now (negative: the deadline has passed). Each case also gets an "opened"
# entry and one entry per ticket; "actions" are the rest of its history, as
# (hours ago, staff, action type, note, new status or None).

RECENT_CASES = [
    {   # A key account's medical supplies, crushed by Keystone on PA-3, and an angry ticket.
        "tracking": "TRK-DSS5DG",
        "route": "PA-3", "city": "Allentown", "customer_id": 22, "package": "Medical supplies",
        "created_h": 26, "promised_h": -3, "order_status": "completed",
        "type": "damaged", "detected_by": "carrier_event", "detected_h": 4,
        "events": [("carrier_portal", "picked_up", 24, None), ("carrier_portal", "in_transit", 10, None),
                   ("carrier_portal", "damaged", 4, "Carton crushed, contents visible"),
                   ("carrier_portal", "delivered", 4, "Signed for with damage noted")],
        "tickets": [("Second damaged delivery", 2, "lena")],
        "status": "open",
    },
    {   # Another wrong address in Elizabeth on NJ-7.
        "tracking": "TRK-VU3TZ2",
        "route": "NJ-7", "city": "Elizabeth", "customer_id": 38, "package": "Board game",
        "created_h": 8, "promised_h": -1, "order_status": "under-review",
        "type": "wrong_address", "detected_by": "driver_report", "detected_h": 3,
        "driver_note": "vacant lot",
        "events": [("driver_app", "out_for_delivery", 5, None), ("driver_app", "not_delivered", 3, None)],
        "status": "open",
    },
    {   # Key account says nobody knocked; Dana is on it.
        "tracking": "TRK-2VHWD4",
        "route": "NJ-7", "city": "Newark", "customer_id": 24, "package": "Restaurant supplies",
        "created_h": 9, "promised_h": 3, "order_status": "under-review",
        "type": "failed_attempt", "detected_by": "driver_report", "detected_h": 5,
        "driver_note": "not home AGAIN",
        "events": [("driver_app", "out_for_delivery", 6, None), ("driver_app", "not_delivered", 5, None)],
        "tickets": [("home ALL DAY", 4, "omar")],
        "status": "in_progress", "owner": "dana",
        "actions": [(4.5, "dana", "assigned", "Assigned to Dana Whitfield", "in_progress"),
                    (4, "dana", "called_customer", "Left a voicemail.", None)],
    },
    {   # Tri-State missed a pickup; waiting on them.
        "tracking": "TRK-Q4YYGH",
        "route": "NY-2", "city": "Staten Island", "customer_id": 29, "package": "Coffee beans (2 bags)",
        "created_h": 10, "promised_h": 5, "order_status": "pending",
        "type": "missed_pickup", "detected_by": "carrier_event", "detected_h": 6,
        "events": [("carrier_portal", "pickup_missed", 6, "Dock closed at arrival")],
        "tickets": [("pallet ready", 5, "lena")],
        "status": "waiting", "waiting_on": "carrier", "owner": "marcus",
        "actions": [(5.5, "marcus", "assigned", "Assigned to Marcus Lee", "in_progress"),
                    (5, "marcus", "contacted_carrier", "Tri-State will pick up first thing tomorrow.", None),
                    (5, "marcus", "status_changed", "Waiting on carrier for the new pickup time.", "waiting")],
    },
    {   # Overdue for a key account, with a furious ticket. Nobody has it yet.
        "tracking": "TRK-9739SC",
        "route": "NJ-12", "city": "Cherry Hill", "customer_id": 21, "package": "Auto parts",
        "created_h": 28, "promised_h": -2, "order_status": "pending",
        "type": "delay", "detected_by": "carrier_event", "detected_h": 2,
        "events": [("carrier_portal", "picked_up", 26, None), ("carrier_portal", "in_transit", 20, None),
                   ("carrier_portal", "delay_reported", 2, "Truck breakdown on I-295")],
        "tickets": [("Third time asking", 1, "omar")],
        "status": "open",
    },
    {   # Refused at the door; Priya couldn't reach the customer.
        "tracking": "TRK-MUKR6Y",
        "route": "PA-1", "city": "Philadelphia", "customer_id": 37, "package": "Kitchen blender",
        "created_h": 12, "promised_h": -6, "order_status": "under-review",
        "type": "refused", "detected_by": "driver_report", "detected_h": 7,
        "driver_note": "never ordered it",
        "events": [("driver_app", "out_for_delivery", 9, None), ("driver_app", "not_delivered", 7, None)],
        "status": "in_progress", "owner": "priya",
        "actions": [(6.5, "priya", "assigned", "Assigned to Priya Raman", "in_progress"),
                    (6, "priya", "called_customer", "No answer, left a message.", None)],
    },
    {   # Leaking package; the driver wouldn't leave it.
        "tracking": "TRK-UAZNQP",
        "route": "NJ-3", "city": "Edison", "customer_id": 32, "package": "Printer ink",
        "created_h": 6, "promised_h": 4, "order_status": "under-review",
        "type": "damaged", "detected_by": "driver_report", "detected_h": 1,
        "driver_note": "smells like chemicals",
        "events": [("driver_app", "out_for_delivery", 2, None), ("driver_app", "not_delivered", 1, None)],
        "status": "open",
    },
    {   # Keystone delay on DE-1; waiting for the customer to pick a day.
        "tracking": "TRK-VSDS2V",
        "route": "DE-1", "city": "Dover", "customer_id": 40, "package": "Winter jacket",
        "created_h": 30, "promised_h": -7, "order_status": "pending",
        "type": "delay", "detected_by": "carrier_event", "detected_h": 8,
        "events": [("carrier_portal", "picked_up", 28, None),
                   ("carrier_portal", "delay_reported", 8, "Missed the Dover linehaul")],
        "tickets": [("supposed to arrive today", 6, "lena")],
        "status": "waiting", "waiting_on": "customer", "owner": "dana",
        "actions": [(7.5, "dana", "assigned", "Assigned to Dana Whitfield", "in_progress"),
                    (7, "dana", "called_customer", "Asked whether Friday works; waiting for a reply.", None),
                    (7, "dana", "status_changed", "Waiting on customer.", "waiting")],
    },
    {   # A driver felt unsafe at the address, half an hour ago.
        "tracking": "TRK-S7JQ7R",
        "route": "NY-5", "city": "Yonkers", "customer_id": 30, "package": "Auto parts",
        "created_h": 4, "promised_h": 6, "order_status": "under-review",
        "type": "other", "detected_by": "driver_report", "detected_h": 0.5,
        "driver_note": "aggressive",
        "events": [("driver_app", "out_for_delivery", 2, None), ("driver_app", "not_delivered", 0.5, None)],
        "status": "open",
    },
    {   # Old office address in Elizabeth; Marcus has the new one, redelivery pending.
        "tracking": "TRK-TAGDBY",
        "route": "NJ-7", "city": "Elizabeth", "customer_id": 28, "package": "Flower pots",
        "created_h": 24, "promised_h": -16, "order_status": "under-review",
        "type": "wrong_address", "detected_by": "driver_report", "detected_h": 20,
        "driver_note": "stop at 400",
        "events": [("driver_app", "out_for_delivery", 21, None), ("driver_app", "not_delivered", 20, None)],
        "tickets": [("our old office", 18, "omar")],
        "status": "in_progress", "owner": "marcus",
        "actions": [(19, "marcus", "assigned", "Assigned to Marcus Lee", "in_progress"),
                    (18, "marcus", "called_customer", "Customer gave the new address: 120 Main St.", None),
                    (17.5, "marcus", "confirmed_address", "Address updated; redelivery needs a slot.", None)],
    },
    {   # Resolved today: Keystone water damage, reshipped.
        "tracking": "TRK-6DWRRH",
        "route": "PA-3", "city": "Bethlehem", "customer_id": 23, "package": "Paper (10 reams)",
        "created_h": 30, "promised_h": -8, "order_status": "completed",
        "type": "damaged", "detected_by": "carrier_event", "detected_h": 9,
        "events": [("carrier_portal", "picked_up", 28, None), ("carrier_portal", "damaged", 9, "Water damage in trailer"),
                   ("carrier_portal", "delivered", 9, None), ("system", "reshipped", 6, "Replacement shipped")],
        "status": "resolved", "owner": "priya", "outcome": "reshipped", "resolved_h": 2,
        "actions": [(8.5, "priya", "assigned", "Assigned to Priya Raman", "in_progress"),
                    (8, "priya", "contacted_carrier", "Keystone sent photos: water got into their trailer.", None),
                    (7, "priya", "requested_reship", "Replacement requested from the warehouse.", None),
                    (2, "priya", "status_changed", "Resolved: reshipped", "resolved")],
        "messages": [(7, "priya")],
    },
    {   # Resolved today: missed yesterday, redelivered this afternoon.
        "tracking": "TRK-6WRR79",
        "route": "NJ-3", "city": "New Brunswick", "customer_id": 39, "package": "Yoga mat",
        "created_h": 30, "promised_h": -6, "order_status": "completed",
        "type": "failed_attempt", "detected_by": "driver_report", "detected_h": 26,
        "driver_note": "Rang twice",
        "events": [("driver_app", "out_for_delivery", 27, None), ("driver_app", "not_delivered", 26, None),
                   ("driver_app", "out_for_delivery", 3, None), ("driver_app", "delivered", 1.5, None)],
        "status": "resolved", "owner": "dana", "outcome": "redelivered", "resolved_h": 1,
        "actions": [(25, "dana", "assigned", "Assigned to Dana Whitfield", "in_progress"),
                    (24, "dana", "called_customer", "Customer will be home after 3 PM today.", None),
                    (24, "dana", "scheduled_redelivery", "Redelivery on today's afternoon run.", None),
                    (1, "dana", "status_changed", "Resolved: redelivered", "resolved")],
        "messages": [(24, "dana")],
    },
]

# --- Contract-carrier orders on their way, with nothing wrong yet ----------------
#
# The sample CSV files (backend/samples/, app/exceptions/import_samples.py) put
# carrier events on these: a contract carrier's events only come in by CSV, and
# the import turns down carrier events for fleet orders. Same fields and units as
# RECENT_CASES, without a case. Created more than 3 hours ago, so the dispatch
# tests (which look at orders from the first live demo order on) never see them,
# and promised far enough ahead that the delay rule leaves them alone for a day.

IN_TRANSIT_ORDERS = [
    {   # A key account's pharmacy order on Keystone's PA-3; the good sample reports it damaged.
        "tracking": "TRK-TUXK3S",
        "route": "PA-3", "city": "Easton", "customer_id": 26, "package": "Medical supplies",
        "created_h": 9, "promised_h": 28,
        "events": [("carrier_portal", "picked_up", 7, None)],
    },
    {   # Tri-State on NJ-12; the good sample reports a delay, then the customer calls about it.
        "tracking": "TRK-R6QKJB",
        "route": "NJ-12", "city": "Camden", "customer_id": 36, "package": "Medical supplies",
        "created_h": 8, "promised_h": 30,
        "events": [("carrier_portal", "picked_up", 6, None)],
    },
    {   # Tri-State on NY-2, not picked up yet; the good sample reports the pickup missed.
        "tracking": "TRK-XVRTS7",
        "route": "NY-2", "city": "Brooklyn", "customer_id": 31, "package": "Board game",
        "created_h": 7, "promised_h": 32,
        "events": [],
    },
    {   # Keystone on DE-1, on the truck; the good sample delivers it.
        "tracking": "TRK-JSS44U",
        "route": "DE-1", "city": "Wilmington", "customer_id": 33, "package": "Pet food",
        "created_h": 10, "promised_h": 26,
        "events": [("carrier_portal", "picked_up", 8, None), ("carrier_portal", "in_transit", 5, None)],
    },
]

# Every tracking number the seed fixes by hand (the history draws the rest at random).
FIXED_TRACKING = [spec["tracking"] for spec in RECENT_CASES + IN_TRANSIT_ORDERS]
