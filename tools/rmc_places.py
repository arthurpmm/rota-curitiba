"""Append places of the metropolitan cities (OpenStreetMap) to places.json, plus each city as a place.

Uses the same categories as places.py (OSM tag -> app category). A place already in places.json with the
same name within 200 m is not added twice.
Input: rmc_places.txt (city|name|amenity|shop|tourism|leisure|healthcare|cuisine|addr:street|addr:housenumber|lat|lon)
       rmc_towns.json ([[name, x, y, population], ...])
Usage: python3 -I rmc_places.py <rmc_places.txt> <rmc_towns.json> <places.json>
"""
import json, math, os, re, sys, unicodedata, collections
src, townsf, placesf = sys.argv[1], sys.argv[2], sys.argv[3]
head = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "places.py"), encoding="utf-8").read().split("places = []")[0]
exec(head.split('osm, datafile, out = sys.argv[1], sys.argv[2], sys.argv[3]')[1])     # LAT0, LON0, KX, KY, norm, CAT, KEYS, CUIS
places = json.load(open(placesf, encoding="utf-8"))
G = collections.defaultdict(list)
for i, p in enumerate(places): G[(int(p[2] // 150), int(p[3] // 150))].append(i)
def add(name, cat, x, y, detail):
    k = norm(name); cell = (int(x // 150), int(y // 150))
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for j in G[(cell[0] + dx, cell[1] + dy)]:
                if norm(places[j][0]) == k and math.hypot(places[j][2] - x, places[j][3] - y) < 200: return 0
    G[cell].append(len(places)); places.append([name, cat, round(x), round(y), detail]); return 1
SKIPTYPE = ("parking", "parking entrance", "bench", "waste basket", "toilets", "shelter", "parking space", "bicycle parking", "telephone", "drinking water", "vending machine",
            "recycling", "post box", "clock", "waste disposal")
n = collections.Counter()
for ln in open(src, encoding="utf-8"):
    r = ln.rstrip("\n").split("|")
    if len(r) != 12 or not r[1].strip(): continue
    city, r = r[0], r[1:]
    try: la, lo = float(r[9]), float(r[10])
    except ValueError: continue
    cat = None
    for i, k in enumerate(KEYS):
        v = r[1 + i]
        if v and v in CAT[k]: cat = CAT[k][v]; break
    typ = ""
    if not cat:
        for i, k in enumerate(KEYS):
            if r[1 + i]: typ = r[1 + i].replace("_", " ").replace(";", ", ").capitalize(); break
        typ = {"Yes": "Shop", "Bbq": "Barbecue grill", "Copyshop": "Copy shop", "General": "General store"}.get(typ, typ)
        if not typ or typ.lower() in SKIPTYPE: continue
        cat = "place"
    cu = ", ".join(c for c in (CUIS.get(c.strip()) for c in r[6].split(";") if c.strip()) if c)
    addr = (r[7] + (", " + r[8] if r[8] else "")) if r[7] else ""
    detail = " · ".join(v for v in (typ, cu, addr, city) if v)
    n["added" if add(r[0].strip(), cat, (lo - LON0) * KX, (la - LAT0) * KY, detail) else "dup"] += 1
for name, x, y, pop in json.load(open(townsf, encoding="utf-8")):
    if name != "Curitiba": n["towns"] += add(name, "place", x, y, "Município")
json.dump(places, open(placesf, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
print(dict(n), "total", len(places))
