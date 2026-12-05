"""Category mapping for collected deals (rules only, no API needed)."""

from __future__ import annotations

import re
from typing import Dict, List

# Feed aisle (DealNews-style) -> site category
SOURCE_CATEGORY_MAP: Dict[str, str] = {
    "hand tools": "Tools & Auto",
    "power tools": "Tools & Auto",
    "tools": "Tools & Auto",
    "auto": "Tools & Auto",
    "automotive": "Tools & Auto",
    "car care": "Tools & Auto",
    "toys & hobbies": "Kids",
    "toys": "Kids",
    "baby": "Kids",
    "baby gear": "Kids",
    "kids & baby": "Kids",
    "clothing & accessories": "Fashion",
    "shoes": "Fashion",
    "jewelry & watches": "Fashion",
    "handbags": "Fashion",
    "eyewear": "Fashion",
    "luggage": "Fashion",
    "refrigerators & freezers": "Home & Kitchen",
    "kitchen": "Home & Kitchen",
    "kitchen & dining": "Home & Kitchen",
    "cookware": "Home & Kitchen",
    "office chairs": "Furniture",
    "computer desks": "Furniture",
    "furniture": "Furniture",
    "bed & bath": "Home & Kitchen",
    "home decor": "Home & Kitchen",
    "tv stands": "Furniture",
    "vacuums": "Home & Kitchen",
    "appliances": "Home & Kitchen",
    "patio & garden": "Home & Kitchen",
    "small appliances": "Home & Kitchen",
    "tvs": "Tech",
    "computers": "Tech",
    "laptops": "Tech",
    "tablets": "Tech",
    "phones": "Tech",
    "headphones": "Tech",
    "cameras": "Tech",
    "video games": "Tech",
    "networking": "Tech",
    "medicine & medical": "Beauty",
    "health & beauty": "Beauty",
    "beauty": "Beauty",
    "personal care": "Beauty",
    "sports & outdoors": "Sports & Outdoors",
    "fitness": "Sports & Outdoors",
    "outdoor": "Sports & Outdoors",
    "pets": "Pets",
    "pet supplies": "Pets",
    "office": "Other",
    "travel": "Other",
    "food & grocery": "Home & Kitchen",
    "grocery": "Home & Kitchen",
    "electronics": "Tech",
}

# Brands that settle the category on their own (weight 5)
BRAND_MAP: Dict[str, str] = {
    "milwaukee": "Tools & Auto",
    "dewalt": "Tools & Auto",
    "ryobi": "Tools & Auto",
    "makita": "Tools & Auto",
    "craftsman": "Tools & Auto",
    "klein tools": "Tools & Auto",
    "bosch": "Tools & Auto",
    "ridgid": "Tools & Auto",
    "ansi": "Tech",
    "arlo": "Tech",
    "ring ": "Tech",
    "eufy": "Tech",
    "google nest": "Tech",
    "kreg": "Tools & Auto",
    "kobalt": "Tools & Auto",
    "lego": "Kids",
    "melissa & doug": "Kids",
    "fisher-price": "Kids",
    "anker": "Tech",
    "sony": "Tech",
    "samsung": "Tech",
    "lg ": "Tech",
    "jbl": "Tech",
    "logitech": "Tech",
    "dyson": "Home & Kitchen",
    "ninja": "Home & Kitchen",
    "instant pot": "Home & Kitchen",
    "keurig": "Home & Kitchen",
    "cosrx": "Beauty",
    "cerave": "Beauty",
    "laneige": "Beauty",
    "olaplex": "Beauty",
    "furbo": "Pets",
    "nikon": "Tech",
    "canon": "Tech",
    "levi": "Fashion",
    "skechers": "Fashion",
    "nike": "Fashion",
    "adidas": "Fashion",
    "crocs": "Fashion",
}

# keyword -> category (weight 1 per hit); phrases are matched on the padded lower text
CATEGORY_KEYWORDS: List[tuple] = [
    ("Pets", ["dog ", "dogs", "cat litter", "cat tree", "cat food", "kitten", "puppy", "pet ",
              "pets", "aquarium", "leash", "chew toy", "cat toy", "litter box", "dog food"]),
    ("Kids", ["kids", "kid ", "toddler", "baby", "infant", "stroller", "toy", "toys", "doll",
              "puzzle", "board game", "children", "nursery", "sippy", "preschool", "blocks set"]),
    ("Beauty", ["beauty", "skincare", "skin care", "lip mask", "lipstick", "makeup", "cosmetic",
                "shampoo", "conditioner", "serum", "moisturizer", "fragrance", "perfume",
                "cologne", "nail polish", "nail art", "manicure", "shaver", "shave",
                "deodorant", "lotion", "sunscreen", "hair dryer", "curling", "straightener",
                "essence", "cleanser", "retinol", "mascara", "eyeshadow"]),
    ("Tech", ["tv", "television", "laptop", "monitor", "headphone", "earbud", "earplug",
              "speaker", "camera", "iphone", "ipad", "android", "tablet", "charger", "charging",
              "ssd", "hard drive", "gaming", "console", "xbox", "playstation", "nintendo",
              "smart home", "wireless", "bluetooth", "printer", "keyboard", "mouse", "router",
              "drone", "power bank", "usb", "hdmi", "projector", "smartwatch", "airtag",
              "alexa", "echo dot", "streaming", "gpu", "webcam", "microphone", "soundbar",
              "vr headset", "e-reader", "kindle", "doorbell", "security camera", "photo frame",
              "display", "software", "office 20", "antivirus", "iphone", "airpods", "buds",
              "gimbal", "tripod", "ring light", "smart plug", "mesh wifi", "nas"]),
    ("Tools & Auto", ["drill", "wrench", "screwdriver", "socket", "tool set", "tools", "saw ",
                      "ladder", "tire", "motor oil", "automotive", "garage", "impact driver",
                      "impact socket", "tape measure", "jump starter", "dash cam", "carplay",
                      "nailer", "stapler", "battery pack", "work light", "tool box", "battery kit",
                      "jig", "pocket-hole", "utility knife", "blower", "socket set",
                      "vacuum cleaner for car", "pressure washer"]),
    ("Sports & Outdoors", ["bike", "bicycle", "treadmill", "dumbbell", "kettlebell", "yoga",
                           "camping", "tent", "kayak", "paddle", "hiking", "fishing", "golf",
                           "ski", "snowboard", "cooler", "fitness", "exercise",
                           "resistance band", "protein", "pickleball", "tennis", "backpacking",
                           "sleeping bag", "hunting", "e-bike", "scooter"]),
    ("Fashion", ["shirt", "sweatshirt", "hoodie", "sweater", "dress", "jacket", "jeans", "pants",
                 "shorts", "sneaker", "shoe", "boot", "watch", "wallet", "handbag", "purse",
                 "sunglass", "sock", "underwear", "bra ", "apparel", "clothing", "coat",
                 "scarf", "belt", "leggings", "luggage", "suitcase", "spinner", "backpack"]),
    ("Furniture", ["furniture", "sofa", "couch", "sectional", "loveseat", "recliner", "futon",
                   "ottoman", "office chair", "gaming chair", "dining chair", "accent chair",
                   "desk chair", "armchair", "bar stool", "chair", "desk", "dining table",
                   "coffee table", "end table", "side table", "nightstand", "dresser",
                   "bookshelf", "bookcase", "bed frame", "headboard", "bunk bed", "mattress",
                   "tv stand", "console table", "wardrobe", "armoire", "sideboard",
                   "storage cabinet", "shoe cabinet", "vanity table", "patio set"]),
    ("Home & Kitchen", ["kitchen", "cookware", "blender", "coffee", "espresso", "air fryer",
                        "vacuum", "bedding", "sheet", "pillow", "comforter", "lamp",
                        "light", "rug", "curtain",
                        "storage", "organizer", "fridge", "refrigerator", "freezer", "oven",
                        "microwave", "dishwasher", "patio", "garden", "decor", "candle",
                        "humidifier", "heater", "fan", "smoker", "grill", "knife",
                        "cutting board", "food storage", "water bottle", "tumbler", "mug",
                        "plate", "bowl", "cleaning", "trash", "shelf", "mirror", "plant",
                        "fertilizer", "lantern", "blanket", "towel", "bath", "shower", "soap",
                        "laundry", "fireplace", "ice cream", "slush",
                        "espresso machine", "food processor", "stand mixer"]),
]

SITE_CATEGORIES = [
    "Home & Kitchen", "Beauty", "Tech", "Pets", "Kids",
    "Fashion", "Sports & Outdoors", "Tools & Auto", "Furniture", "Other",
]


_FURNITURE_ACCESSORY = re.compile(
    r"\b(?:cushions?|toppers?|slipcovers?|covers?|protectors?|pads?|mats?|lamps?|"
    r"organizers?|casters?|wheels|risers?|legs)\b")


_FURNITURE_WORDS = next(words for cat, words in CATEGORY_KEYWORDS if cat == "Furniture")


def _norm(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip().lower())


def classify(text: str, source_category: str = "") -> str:
    hay = " " + _norm(text) + " "
    src = _norm(source_category)

    scores: Dict[str, int] = {}

    for brand, cat in BRAND_MAP.items():
        if brand in hay:
            scores[cat] = scores.get(cat, 0) + 5

    if src:
        mapped = SOURCE_CATEGORY_MAP.get(src)
        if not mapped:
            for key, value in SOURCE_CATEGORY_MAP.items():
                if key in src:
                    mapped = value
                    break
        if mapped:
            scores[mapped] = scores.get(mapped, 0) + 3

    for cat, words in CATEGORY_KEYWORDS:
        hits = sum(1 for w in words if w in hay)
        if hits:
            scores[cat] = scores.get(cat, 0) + hits

    # a named piece of furniture ("tv stand", "bookshelf") outweighs the generic
    # word inside it ("tv", "shelf"); bare "chair"/"desk" stay at one point
    if "Furniture" in scores and any(w in hay for w in _FURNITURE_WORDS
                                     if w not in ("chair", "desk", "furniture")):
        scores["Furniture"] += 1

    # a cushion, cover or topper is an accessory, not a piece of furniture
    if "Furniture" in scores and _FURNITURE_ACCESSORY.search(hay):
        scores.pop("Furniture")
        scores["Home & Kitchen"] = scores.get("Home & Kitchen", 0) + 1
    # a dog sofa or a toddler's table set belongs with pets / kids
    for owner in ("Pets", "Kids"):
        if "Furniture" in scores and owner in scores:
            scores[owner] += scores.pop("Furniture")

    if not scores:
        return "Other"
    # highest score; ties resolved by the declaration order of SITE_CATEGORIES
    return max(scores.items(), key=lambda kv: (kv[1], -SITE_CATEGORIES.index(kv[0])))[0]
