"""Conservative, deterministic variant keys. Missing attributes never imply a match."""

import hashlib
import re
import unicodedata


def terms(text):
    raw = unicodedata.normalize("NFKC", text or "").casefold()
    raw = re.sub(r"\bone[\s-]*plus(?=\s|\d|$)", "oneplus ", raw)
    raw = re.sub(r"\b(samsung|apple)(?=galaxy|iphone)", r"\1 ", raw)
    raw = re.sub(r"(?<=\d)\s*[×x]\s*(?=\d)", "x", raw)
    raw = re.sub(r"\b(\d+)(gb|tb)(ram|rom|storage)\b", r"\1\2 \3", raw)
    raw = re.sub(r"\b(smart\s*phones?|mobile phones?|cell phones?)\b", "smartphone", raw)
    raw = re.sub(r"\bi[\s-]+phone\b", "iphone", raw)
    raw = re.sub(r"\b([45])[ -]+g\b", r"\1g", raw)
    raw = re.sub(r"(\d)\+(?=\s|$|[,)])", r"\1 plus", raw)
    raw = re.sub(r"(\d)\s+(gb|tb|mb|mah|mm|hz)\b", r"\1\2", raw)
    raw = re.sub(r"\b(iphone|galaxy|pixel|oneplus)\s*(?=\d|[asmfz]\d)", r"\1 ", raw)
    raw = re.sub(r"\b([asmfz])\s+(\d{2,3})\b", r"\1\2", raw)
    raw = re.sub(r"\b(\d{2})(pro|max|plus|mini)\b", r"\1 \2", raw)
    raw = re.sub(r"\bgrey\b", "gray", raw)
    return " ".join(re.findall(r"[^\W_]+(?:\.\d+)?", raw))


def matches(text, query):
    title, search = terms(text), terms(query)
    # Do not let a case, cable or screen protector satisfy a handset query.
    if PHONE.search(search) and not ACCESSORY.search(search) and ACCESSORY.search(title):
        return 0
    words, parts = title.split(), search.split()
    if not words:
        return 0

    # Titles often split model codes with punctuation (WH-1000XM5 vs WH1000XM5).
    def codes(text):
        return re.sub(r"\b([a-z]{1,5})[\s-]+(\d{3,}[a-z]+\d*)\b", r"\1\2", text)

    words.extend(codes(title).split())
    parts = codes(search).split()
    if HANDSET.search(search) and HANDSET.search(title) and not ACCESSORY.search(search):
        # The same phone may be listed without a brand prefix or a category.
        parts = [p for p in parts if p not in {"phone", "mobile", "smartphone", "storage", "rom"}]
        for family, brand in [("iphone", "apple"), ("galaxy", "samsung"), ("pixel", "google")]:
            if family in words:
                words.append(brand)
        if "smartphone" in words:
            words.extend(["phone", "mobile"])
        if "samsung" in words and any(re.fullmatch("[asmfz][0-9]{2,3}", w) for w in words):
            words.append("galaxy")
        words.extend(w[:-2] for w in words[:] if w in {"64gb", "128gb", "256gb", "512gb", "1024gb"})
        if "ram" in parts and "ram" not in words:
            # Keep explicit RAM constraints. A second storage number alone is ambiguous.
            return 0
    return int(
        bool(parts)
        and all(
            any(w.startswith(part) if part.isalpha() else w == part for w in words)
            for part in parts
        )
    )


PHONE = re.compile(r"\b(?:iphone|galaxy|pixel|smartphone|samsung [amsfz]\d+|oneplus \d+)\b")
HANDSET = re.compile(r"\b(?:(?:iphone|pixel|oneplus) \d+\w*|(?:galaxy|samsung) [amsfz]\d+\w*)\b")
ACCESSORY = re.compile(
    r"\b(?:cases?|covers?|tempered glass|screen guard|screen protector|back panel|"
    r"camera lens protector|bumper|replacement|phone holder|adapter for|charger for|cable for|"
    r"compatible with|skin for|protective film|lens guard)\b"
)


def store_query(code, query):
    """Steer Amazon's first page toward phones without an extra lookup."""
    name = terms(query)
    if (
        code != "amazon"
        or not HANDSET.search(name)
        or ACCESSORY.search(name)
        or re.search(
            r"\b(?:charger|cable|stand|adapter|glass|battery|skin|protector|screen|mount|"
            r"holder|headphones|earphones|buds|watch|mobile|phone|smartphone)\b",
            name,
        )
    ):
        return query
    # Expand compact handset names for Amazon, preserving requested attributes.
    query = re.sub(r"\b(iphone|pixel|oneplus|galaxy)(?=\d|[asmfz]\d)", r"\1 ", query, flags=re.I)
    if "iphone" in name.split():
        return re.sub(r"^apple\s+(?=iphone)", "", query, flags=re.I)
    return query + " smartphone" if len(query) <= 89 else query


COLOURS = (
    "natural titanium",
    "desert titanium",
    "white titanium",
    "black titanium",
    "awesome light gray",
    "awesome graphite",
    "awesome olive",
    "awesome black",
    "light violet",
    "blue titanium",
    "space black",
    "midnight blue",
    "light blue",
    "dark blue",
    "phantom black",
    "mint green",
    "rose gold",
    "space grey",
    "space gray",
    "black",
    "blue",
    "white",
    "green",
    "red",
    "yellow",
    "pink",
    "purple",
    "gold",
    "silver",
    "midnight",
    "starlight",
    "teal",
    "ultramarine",
    "lavender",
    "graphite",
    "grey",
    "gray",
    "mint",
    "orange",
    "coral",
    "titanium",
)
BRANDS = (
    "apple",
    "samsung",
    "oneplus",
    "google",
    "motorola",
    "realme",
    "xiaomi",
    "redmi",
    "poco",
    "oppo",
    "vivo",
    "nothing",
    "iqoo",
    "sony",
    "jbl",
    "bose",
    "lenovo",
    "asus",
    "dell",
    "hp",
)
UNSAFE = re.compile(
    r"\b(case|cover|protector|compatible|refurbished|renewed|used|for|bundle|combo|pack|replacement|skin|unlocked|imported|preowned|open box)\b"
)


def classify(item):
    title = item["title"].strip()
    if re.match(r"^iphone\s*\d", title, re.I):
        title = "Apple " + title
    name = terms(title)
    brand = next((b for b in BRANDS if name.startswith(b + " ")), None)
    stated = terms(item.get("brand") or "")
    base = {"brand": brand.title()} if brand else {}
    if not brand or (stated and brand != stated) or "..." in title or "…" in title:
        return base
    # Long Amazon phone titles often place the model/capacity before a colon
    # and the colour after a dash. Only drop marketing text with unambiguous specs.
    head = terms(title.split(":", 1)[0])
    if brand == "apple" and ":" in title:
        name = name.replace("built for apple intelligence", "apple intelligence")
    if (
        brand == "apple"
        and ":" in title
        and re.fullmatch(
            r"apple iphone \d{1,2}e?(?: pro max| plus| pro| mini| air)? \d+(?:gb|tb)", head
        )
        and not ACCESSORY.search(name)
        and not UNSAFE.search(name)
        and not re.search(r"\bapple\s*care\b", name)
        and len(re.findall(r"\b\d+(?:gb|tb)\b", name)) == 1
    ):
        tail = terms(re.split(r"\s+[-–—]\s+|[;|]", title)[-1])
        if tail in COLOURS:
            name = head + " " + tail
    # An explicit 5G tag can be omitted on these iPhone listings.
    if brand == "apple" and not UNSAFE.search(name) and not re.search(r"\bapple\s*care\b", name):
        plain = re.fullmatch(
            r"(apple iphone \d{1,2}e?(?: pro max| plus| pro| mini| air)?)(?: 5g)? (.+)", name
        )
        if plain:
            name = plain[1] + " " + plain[2]
    if UNSAFE.search(name):
        return base
    # Normalize Samsung listings which omit the Galaxy family name.
    samsung = re.fullmatch(
        r"samsung (?:galaxy )?([amsfz]\d{2,3}(?: plus| ultra| fe)?(?: 5g)?)\s+(.+)", name
    )
    if (
        samsung
        and len(re.findall(r"\b\d+gb\b", name)) == 2
        and not re.search(r"\b(?:edition|refurbished|bundle|renewed)\b", name)
    ):
        name = "samsung galaxy " + samsung[1] + " " + samsung[2]
    body = name[len(brand) :].strip()
    colour = next((c for c in COLOURS if " " + c + " " in " " + body + " "), None)
    if not colour:
        return base
    rest = (" " + body + " ").replace(" " + colour + " ", " ", 1).strip()
    if any(" " + c + " " in " " + rest + " " for c in COLOURS):
        return base
    capacities = re.findall(r"\b\d+(?:gb|tb)\b", rest)
    model = " ".join(re.sub(r"\b\d+(?:gb|tb)\b|\bram\b|\bstorage\b", "", rest).split())
    specs = []
    if brand == "apple" and re.fullmatch(
        r"iphone \d{1,2}(?:e)?(?: pro max| plus| pro| mini| air)?", model
    ):
        if len(capacities) != 1 or "ram" in rest.split():
            return base
        specs = [capacities[0]]
        base["category"] = "Phones"
    elif brand in (
        "samsung",
        "oneplus",
        "google",
        "motorola",
        "realme",
        "xiaomi",
        "redmi",
        "poco",
        "oppo",
        "vivo",
        "nothing",
        "iqoo",
    ):
        ram = re.findall(r"\b(\d+gb) ram\b", rest)
        if len(ram) != 1 or len(capacities) != 2 or not re.search(r"\d", model):
            return base
        capacities.remove(ram[0])
        specs = [capacities[0], ram[0] + " ram"]
    elif not (not capacities and re.fullmatch(r"[a-z]{1,8} ?[a-z]*\d{3,}[a-z0-9]*", rest)):
        return base
    if not model or len(model) > 90:
        return base
    if item.get("color") and terms(item["color"]) != colour:
        return base
    variant = " ".join([colour, *specs])
    signature = hashlib.sha256(f"{brand}|{model}|{variant}".encode()).hexdigest()
    return dict(base, shared_id="auto-" + signature, model=model, variant=variant)


def compatible(item, signature):
    """Schedule an update only if the detail title still resolves to the same variant."""
    return classify(item).get("shared_id") == signature
