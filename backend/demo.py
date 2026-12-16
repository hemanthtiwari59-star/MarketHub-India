"""Entirely fictional products and synthetic series. Never loaded into the imports DB."""

from .db import now
from .providers import ADAPTERS, Offer, observe

CATALOG = [
    ("Auralis Studio Pro", "Headphones", "Graphite", "headset", 18990),
    ("Nexa One 5G", "Phones", "Blue · 256 GB · 8 GB", "phone", 32999),
    ("Tempo Watch S4", "Wearables", "Midnight · 44 mm", "watch", 8499),
    ("LumaBook Air 14", "Computers", "Silver · 16 GB · 512 GB", "laptop", 62990),
    ("Echolet Buds X", "Headphones", "Ivory", "buds", 4699),
    ("Prism Shot M2", "Cameras", "Black · 18–55 mm", "camera", 52990),
    ("Auralis Flex", "Headphones", "Sand", "headset", 6999),
    ("Tempo Watch Mini", "Wearables", "Rose · 40 mm", "watch", 3999),
    ("Nexa One 5G", "Phones", "Blue · 128 GB · 8 GB", "phone", 28999),
    ("LumaBook Pro 16", "Computers", "Silver · 32 GB · 1 TB", "laptop", 125999),
    ("Prism Shot Lite", "Cameras", "Black · body only", "camera", 39990),
    ("Echolet Buds Air", "Headphones", "White", "buds", 2499),
]

# Percentage offsets relative to the illustrative endpoint. No marketplace-derived numbers.
OFFSETS = [
    [
        11,
        10,
        13,
        12,
        9,
        9,
        10,
        7,
        6,
        9,
        12,
        11,
        12,
        9,
        10,
        8,
        5,
        6,
        4,
        6,
        7,
        5,
        7,
        4,
        1,
        3,
        4,
        2,
        1,
        0,
    ],
    [5, 7, 6, 5, 6, 4, 3, 4, 2, 4, 5, 4, 7, 5, 2, 1, 3, 2, 0, 2, 4, 3, 2, -1, -2, 0, 1, 0, -2, -3],
]


def seed(db):
    stamp = now()
    observations = []
    for i, (title, category, variant, art, price) in enumerate(CATALOG):
        for side, adapter in enumerate(ADAPTERS.values()):
            if i == 11 and side:
                continue
            for day in range(30):
                delta = OFFSETS[side][day]
                if i:
                    delta = OFFSETS[side][(day + i * 3) % 30] + (i % 3 - 1) * side * 5
                    if day == 29:
                        delta = [-1, -4, -16, -4, -10, -9, 4, 2, 4, 1, 0, -3][i] + (
                            3 if i % 2 else -2
                        ) * side
                amount = round(price * (100 + delta) / 100)
                stock = "out" if (i == 10 or (i == 3 and not side and day == 29)) else "in"
                item = Offer(
                    sku=f"DEMO-{i+1}",
                    title=title,
                    brand=title.split()[0],
                    category=category,
                    model=title,
                    variant=variant,
                    shared_id=f"fixture-{i+1}",
                    price=amount,
                    mrp=round(price * 1.25),
                    stock=stock,
                )
                at = stamp - (29 - day) * 86_400_000
                if day == 0:
                    lid = observe(db, adapter, item, at, art, False)
                    continue
                observations.append(
                    dict(
                        listing=lid, at=at, price=amount * 100, mrp=int(item.mrp) * 100, stock=stock
                    )
                )
    start = db.one("counters", {"_id": "observations"})["value"]
    for i, row in enumerate(observations, 1):
        row["id"] = start + i
    db.collection("observations").insert_many(observations, session=db.session)
    db.change("counters", {"_id": "observations"}, {"value": start + len(observations)})
    db.collection("providers").update_many({}, {"$set": {"last_sync": stamp}}, session=db.session)
