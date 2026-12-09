import json, math, re, sys, unicodedata, collections
fsqf, placesf = sys.argv[1], sys.argv[2]
LAT0, LON0 = -25.4296, -49.2713
KX, KY = 111320*math.cos(math.radians(LAT0)), 110540
def norm(s): return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")
DROP = ["Residential Building","Housing Development","> Road","Bus Line","Bus Stop","Public Transportation","College Classroom","College Lab","College Administrative","Residence Hall",
        "> Structure","Intersection","Event","Home (private)","Bridge","Street","Parking","Rest Area","Moving Target","Tunnel","Neighborhood","City","State","Country","Town","Village",
        "Travel and Transportation > Transportation Service","Platform","Dormitory","Building","Fraternity","Assisted Living","Office Building","Business Center"]
RULES = [("Pizzeria","fastfood"),("Fast Food","fastfood"),("Burger","fastfood"),("Snack Place","fastfood"),("Hot Dog","fastfood"),("Food Truck","fastfood"),("Sandwich","fastfood"),
 ("Bakery","bakery"),("Dessert","cafe"),("Ice Cream","cafe"),("Café","cafe"),("Coffee","cafe"),("Tea","cafe"),("Juice","cafe"),
 ("Bar","bar"),("Pub","bar"),("Brewery","bar"),("Night Club","bar"),("Lounge","bar"),("Restaurant","restaurant"),("Dining and Drinking","restaurant"),
 ("Supermarket","supermarket"),("Grocery","supermarket"),("Convenience","supermarket"),("Butcher","supermarket"),("Fruit and Vegetable","supermarket"),("Food and Beverage Retail","supermarket"),
 ("Farmers Market","market"),("Market","market"),("Shopping Mall","mall"),("Department Store","mall"),("Pharmacy","pharmacy"),("Drugstore","pharmacy"),
 ("Hospital","hospital"),("Emergency","hospital"),("Urgent Care","hospital"),("Dentist","clinic"),("Physician","clinic"),("Doctor","clinic"),("Medical","clinic"),("Health and Medicine","clinic"),
 ("Veterinar","pet"),("Pet","pet"),("Hair","beauty"),("Beauty","beauty"),("Nail","beauty"),("Spa","beauty"),("Barbershop","beauty"),("Health and Beauty","beauty"),
 ("Gym","gym"),("Fitness","gym"),("Yoga","gym"),("Stadium","sport"),("Sports and Recreation","sport"),
 ("College and University","university"),("University","university"),("School","school"),("Preschool","school"),("Education","school"),
 ("Bank","bank"),("ATM","bank"),("Fuel","fuel"),("Gas Station","fuel"),("Church","worship"),("Spiritual","worship"),("Temple","worship"),("Library","library"),
 ("Museum","museum"),("Art Gallery","museum"),("Theater","culture"),("Movie","culture"),("Cinema","culture"),("Music Venue","culture"),("Cultural","culture"),("Arts and Entertainment","culture"),
 ("Hotel","hotel"),("Hostel","hotel"),("Motel","hotel"),("Inn","hotel"),("Lodging","hotel"),("Park","park"),("Garden","park"),("Plaza","park"),("Scenic","sight"),("Monument","sight"),("Landmarks and Outdoors","sight"),
 ("Automotive","car"),("Car","car"),("Bike","bike"),("Bicycle","bike"),("Government","public"),("Police","public"),("Post Office","public"),("Community and Government","public"),
 ("Office","office"),("Coworking","office"),("Factory","office"),("Business and Professional Services","service"),("Retail","shop")]
def cat_of(lbl):
    for k, c in RULES:
        if k in lbl: return c
    return "place"
places = json.load(open(placesf, encoding="utf-8"))
G = collections.defaultdict(list)
for i, p in enumerate(places): G[(p[2]//150, p[3]//150)].append(i)
def dup(name, x, y):
    k = norm(name)[:14]
    for dx in (-1,0,1):
        for dy in (-1,0,1):
            for j in G[(x//150+dx, y//150+dy)]:
                q = places[j]
                if math.hypot(q[2]-x, q[3]-y) < 150 and (norm(q[0])[:14] == k or k in norm(q[0]) or norm(q[0]) in norm(name)): return True
    return False
seen = set(); added = collections.Counter(); skipped = collections.Counter()
for r in json.load(open(fsqf, encoding="utf-8")):
    if r["date_closed"] or not r["name"]: continue
    labels = r["fsq_category_labels"]; lbl = labels[0] if labels else ""
    if any(d in lbl for d in DROP): skipped["noise"] += 1; continue
    name = re.sub(r"\s+", " ", r["name"]).strip()
    if len(name) < 3: continue
    x, y = round((r["longitude"]-LON0)*KX), round((r["latitude"]-LAT0)*KY)
    key = (norm(name), x//60, y//60)
    if key in seen: skipped["dup"] += 1; continue
    seen.add(key)
    if dup(name, x, y): skipped["existing"] += 1; continue
    sub = lbl.split(" > ")[-1] if lbl else ""
    addr = (r["address"] or "").strip()
    detail = " · ".join(v for v in (sub, addr) if v)
    c = cat_of(lbl); added[c] += 1
    G[(x//150, y//150)].append(len(places)); places.append([name, c, x, y, detail])
json.dump(places, open(placesf, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
print("added", sum(added.values()), "skipped", dict(skipped), "total", len(places)); print(added.most_common())
