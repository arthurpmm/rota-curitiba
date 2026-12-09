"""Add Overture Maps places (theme=places) of the metropolitan cities to places.json.

Places outside Curitiba's border with confidence >= 0.6; inside it (already covered by Foursquare + OSM) only confidence >= 0.9
and not closed. A place already present (same name nearby, as in fsq_merge.py) is skipped.

Input: an Overture extract (parquet with id, name, cat, hier, basic, confidence, addr, city, status, lat, lon),
       the Curitiba boundary (Overpass JSON of relation 297514, out geom).
Usage: python3 -I overture_merge.py <rmc.parquet> <curitiba_boundary.json> <places.json>
"""
import json, math, re, sys, unicodedata, collections
import duckdb
from shapely.geometry import LineString, Point
from shapely.ops import polygonize, unary_union
from shapely.prepared import prep

src, bound, placesf = sys.argv[1], sys.argv[2], sys.argv[3]
LAT0, LON0 = -25.4296, -49.2713
KX, KY = 111320*math.cos(math.radians(LAT0)), 110540
def norm(s): return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")

rel = json.load(open(bound))["elements"][0]
ring = [LineString([(p["lon"], p["lat"]) for p in m["geometry"]]) for m in rel["members"] if m["type"] == "way" and m.get("role") == "outer"]
CTB = prep(unary_union(list(polygonize(unary_union(ring)))))

DROP = ("home_service", "real_estate", "manufacturer", "b2b", "corporate_or_business_office", "building_or_construction", "event_or_party_service",
        "design_service", "media_service", "professional_service", "attorney", "technical_service", "industrial", "agricultur", "farm", "structure_and_geography",
        "residential", "housing", "road", "bus_station", "bus_stop", "public_transport", "transportation", "landmark_and_historical_building", "historic_site")
RULES = [("health_food_store", "supermarket"), ("shopping", "shop"), ("cultural*", "culture"), ("nature_reserve", "park"), ("pizza", "fastfood"), ("fast_food", "fastfood"), ("burger", "fastfood"), ("sandwich", "fastfood"), ("hot_dog", "fastfood"), ("food_truck", "fastfood"), ("snack", "fastfood"),
 ("bakery", "bakery"), ("dessert", "cafe"), ("ice_cream", "cafe"), ("cafe", "cafe"), ("coffee", "cafe"), ("tea", "cafe"), ("juice", "cafe"),
 ("bar", "bar"), ("pub", "bar"), ("brewery", "bar"), ("night_club", "bar"), ("lounge", "bar"), ("restaurant", "restaurant"), ("casual_eatery", "restaurant"), ("food_and_drink", "restaurant"), ("eat_and_drink", "restaurant"),
 ("supermarket", "supermarket"), ("grocery", "supermarket"), ("convenience", "supermarket"), ("butcher", "supermarket"), ("food_and_beverage_store", "supermarket"),
 ("farmers_market", "market"), ("market", "market"), ("shopping_mall", "mall"), ("department_store", "shop"), ("pharmacy", "pharmacy"), ("drug_store", "pharmacy"),
 ("hospital", "hospital"), ("emergency", "hospital"), ("urgent_care", "hospital"), ("dental", "clinic"), ("dentist", "clinic"), ("police", "public"), ("law_enforcement", "public"), ("doctor", "clinic"), ("clinic", "clinic"), ("medical", "clinic"), ("health", "clinic"), ("diagnostics", "clinic"),
 ("veterinar*", "pet"), ("animal", "pet"), ("pet", "pet"), ("hair", "beauty"), ("beauty", "beauty"), ("nail", "beauty"), ("spa", "beauty"), ("barber", "beauty"), ("personal_care", "beauty"),
 ("gym", "gym"), ("fitness", "gym"), ("yoga", "gym"), ("stadium", "sport"), ("sport", "sport"),
 ("college", "university"), ("university", "university"), ("school", "school"), ("preschool", "school"), ("place_of_learning", "school"), ("education", "school"),
 ("bank", "bank"), ("atm", "bank"), ("financial", "bank"), ("gas_station", "fuel"), ("fuel", "fuel"), ("church", "worship"), ("place_of_worship", "worship"), ("religious_organization", "worship"), ("temple", "worship"),
 ("library", "library"), ("museum", "museum"), ("art_gallery", "museum"), ("theat*", "culture"), ("cinema", "culture"), ("movie", "culture"), ("music_venue", "culture"), ("arts_and_entertainment", "culture"),
 ("hotel", "hotel"), ("hostel", "hotel"), ("motel", "hotel"), ("inn", "hotel"), ("lodging", "hotel"), ("accommodation", "hotel"), ("park", "park"), ("garden", "park"), ("plaza", "park"),
 ("scenic", "sight"), ("monument", "sight"), ("attraction", "sight"), ("automotive", "car"), ("auto", "car"), ("vehicle", "car"), ("car", "car"), ("bicycle", "bike"), ("bike", "bike"),
 ("government", "public"), ("police", "public"), ("post_office", "public"), ("public_service", "public"), ("community", "public"), ("social_or_community_service", "public"),
 ("coworking", "office"), ("office", "office"), ("service", "service"), ("store", "shop"), ("shop", "shop"), ("retail", "shop")]
def cat_of(h):
    """most specific taxonomy level first; a rule matches whole words of it ("bar" matches hookah_bar, not barber)"""
    for level in reversed(h.split(">")):
        words = level.split("_")
        for k, c in RULES:
            kw = k.strip("_").split("_")
            if any(words[i:i+len(kw)] == kw for i in range(len(words))) or (k.endswith("*") and any(w.startswith(k[:-1]) for w in words)): return c
    return "place"
BADCASE = re.compile(r"[a-zà-ÿ][ÀÁÂÃÉÊÍÓÔÕÚÇ]")
def label(cat): return (cat or "").replace("_", " ").capitalize()

places = json.load(open(placesf, encoding="utf-8"))
G = collections.defaultdict(list)
for i, p in enumerate(places): G[(p[2]//150, p[3]//150)].append(i)
def dup(name, x, y):
    k = norm(name)[:14]
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for j in G[(x//150+dx, y//150+dy)]:
                q = places[j]
                if math.hypot(q[2]-x, q[3]-y) < 150 and (norm(q[0])[:14] == k or k in norm(q[0]) or norm(q[0]) in norm(name)): return True
    return False

rows = duckdb.sql(f"select name, cat, hier, confidence, addr, city, status, lat, lon from '{src}' where confidence >= 0.6 and name is not null order by confidence desc").fetchall()
seen = set(); added = collections.Counter(); skipped = collections.Counter()
for name, cat, hier, conf, addr, city, status, la, lo in rows:
    if status and status != "open": skipped["closed"] += 1; continue
    if conf < 0.9 and CTB.contains(Point(lo, la)): skipped["curitiba"] += 1; continue
    h = (hier or cat or "")
    if any(d in h for d in DROP): skipped["noise"] += 1; continue
    name = re.sub(r"\s+", " ", name).strip()
    if BADCASE.search(name): name = " ".join(w if w.isupper() and len(w) <= 5 else w.capitalize() for w in name.lower().split(" "))   # "CustÓDia" -> "Custódia"
    if len(name) < 3: continue
    x, y = round((lo-LON0)*KX), round((la-LAT0)*KY)
    key = (norm(name), x//60, y//60)
    if key in seen: skipped["dup"] += 1; continue
    seen.add(key)
    if dup(name, x, y): skipped["existing"] += 1; continue
    detail = " · ".join(v for v in (label(cat), (addr or "").strip(), (city or "").strip()) if v)
    c = cat_of(h); added[c] += 1
    G[(x//150, y//150)].append(len(places)); places.append([name, c, x, y, detail])
json.dump(places, open(placesf, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
print("added", sum(added.values()), "skipped", dict(skipped), "total", len(places)); print(added.most_common())
