"""Merge OSM places (CSV: name|amenity|shop|tourism|leisure|healthcare|cuisine|addr:street|addr:housenumber|lat|lon)
with the places already in data.json -> places.json [[name, cat, x, y, detail], ...]"""
import json, math, sys, re, unicodedata, collections
osm, datafile, out = sys.argv[1], sys.argv[2], sys.argv[3]
LAT0, LON0 = -25.4296, -49.2713
KX, KY = 111320*math.cos(math.radians(LAT0)), 110540
def norm(s): return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")
# OSM tag -> app category
CAT = {
 "amenity": {"restaurant":"restaurant","fast_food":"fastfood","food_court":"fastfood","cafe":"cafe","ice_cream":"cafe","bar":"bar","pub":"bar","biergarten":"bar","nightclub":"bar",
   "pharmacy":"pharmacy","hospital":"hospital","clinic":"clinic","doctors":"clinic","dentist":"clinic","school":"school","kindergarten":"school","university":"university","college":"university",
   "bank":"bank","atm":"bank","bureau_de_change":"bank","fuel":"fuel","place_of_worship":"worship","library":"library","theatre":"culture","cinema":"culture","arts_centre":"culture","community_centre":"culture",
   "police":"public","townhall":"public","courthouse":"public","post_office":"public","fire_station":"public","social_facility":"public","marketplace":"market","bicycle_rental":"bike","veterinary":"pet"},
 "shop": {"supermarket":"supermarket","convenience":"supermarket","greengrocer":"supermarket","butcher":"supermarket","bakery":"bakery","pastry":"bakery","confectionery":"bakery","mall":"mall","department_store":"mall",
   "clothes":"shop","shoes":"shop","bicycle":"bike","pet":"pet","hairdresser":"beauty","beauty":"beauty","cosmetics":"beauty","chemist":"pharmacy","optician":"shop","books":"shop","electronics":"shop","mobile_phone":"shop",
   "hardware":"shop","doityourself":"shop","furniture":"shop","car":"car","car_repair":"car","car_parts":"car","tyres":"car","kiosk":"shop","gift":"shop","jewelry":"shop","sports":"shop","toys":"shop","florist":"shop","alcohol":"shop","beverages":"shop","variety_store":"shop"},
 "tourism": {"hotel":"hotel","hostel":"hotel","motel":"hotel","guest_house":"hotel","apartment":"hotel","museum":"museum","gallery":"museum","attraction":"sight","viewpoint":"sight","artwork":"sight","zoo":"sight","theme_park":"sight","information":"sight"},
 "leisure": {"park":"park","garden":"park","sports_centre":"sport","stadium":"sport","fitness_centre":"gym","swimming_pool":"sport","water_park":"sport"},
 "healthcare": {"hospital":"hospital","clinic":"clinic","doctor":"clinic","dentist":"clinic","pharmacy":"pharmacy","laboratory":"clinic","physiotherapist":"clinic"},
}
KEYS = ["amenity","shop","tourism","leisure","healthcare"]
CUIS = {"pizza":"pizza","burger":"burgers","japanese":"Japanese","sushi":"sushi","italian":"Italian","brazilian":"Brazilian","regional":"regional","steak_house":"churrascaria","bbq":"churrascaria","coffee_shop":"coffee",
        "chinese":"Chinese","arab":"Arab","mexican":"Mexican","ice_cream":"ice cream","sandwich":"sandwiches","chicken":"chicken","pastel":"pastel","vegetarian":"vegetarian","vegan":"vegan","seafood":"seafood","german":"German","portuguese":"Portuguese","korean":"Korean","thai":"Thai","indian":"Indian","french":"French","bakery":"bakery","acai":"açaí","juice":"juice"}
places = []; seen = []
G = collections.defaultdict(list)
def add(name, cat, x, y, detail):
    k = norm(name); cell = (int(x//150), int(y//150))
    for dx in (-1,0,1):
        for dy in (-1,0,1):
            for j in G[(cell[0]+dx, cell[1]+dy)]:
                p = places[j]
                if norm(p[0]) == k and math.hypot(p[2]-x, p[3]-y) < 200:
                    if not p[4] and detail: p[4] = detail
                    if p[1] in ("", "Place") and cat: p[1] = cat
                    return
    G[cell].append(len(places)); places.append([name, cat, round(x), round(y), detail])
n_osm = 0; n_extra = [0]
for ln in open(osm, encoding="utf-8"):
    r = ln.rstrip("\n").split("|")
    if len(r) != 11 or not r[0].strip(): continue
    try: la, lo = float(r[9]), float(r[10])
    except ValueError: continue
    if not (-25.7 < la < -25.3 and -49.45 < lo < -49.15): continue
    cat = None
    for i, k in enumerate(KEYS):
        v = r[1+i]
        if v and v in CAT[k]: cat = CAT[k][v]; break
    typ = ""
    if not cat:
        for i, k in enumerate(KEYS):
            if r[1+i]: typ = r[1+i].replace("_", " ").replace(";", ", ").capitalize(); break
        typ = {"Yes": "Shop", "Bbq": "Barbecue grill", "Bed": "Beds and mattresses", "Copyshop": "Copy shop", "Banca": "Newsstand", "General": "General store"}.get(typ, typ)
        if not typ or typ.lower() in ("parking", "parking entrance", "bench", "waste basket", "toilets", "shelter", "parking space", "bicycle parking", "telephone", "drinking water", "vending machine", "recycling", "post box", "clock", "waste disposal"): continue
        cat = "place"; n_extra[0] += 1
    cu = [CUIS.get(c.strip()) for c in r[6].split(";") if c.strip()]
    cu = ", ".join(c for c in cu if c)
    addr = (r[7] + (", " + r[8] if r[8] else "")) if r[7] else ""
    detail = " · ".join(x for x in (typ, cu, addr) if x)
    x, y = (lo-LON0)*KX, (la-LAT0)*KY
    add(r[0].strip(), cat, x, y, detail); n_osm += 1
# existing places from URBS / address export
d = json.load(open(datafile, encoding="utf-8"))
OLD = {"Hospital":"hospital","Health":"clinic","School":"school","Shopping":"mall","Church":"worship","Hotel":"hotel","Culture":"culture","Transport":"public","Market":"market","Sport":"sport","Library":"library","City office":"public","Public safety":"public"}
n_old = 0
for name, sub, x, y in d.get("addr", {}).get("pois", []):
    cat = OLD.get(sub, "")
    detail = "" if cat or sub in ("", "Place") else sub      # OSM address places carry "street, number" in sub
    add(name, cat or "place", x, y, detail); n_old += 1
d["addr"]["pois"] = []                                       # places now live in places.json
json.dump(d, open(datafile, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
json.dump(places, open(out, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
print("osm", n_osm, "of which uncategorised", n_extra[0], "old", n_old, "-> places", len(places), collections.Counter(p[1] for p in places).most_common(40))
