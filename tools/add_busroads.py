"""Add the bus-only roads OpenStreetMap closes to other traffic (access=no + bus/psv=designated): the lanes through tube
stations, inside terminals and along canaletas. The road file had dropped them, so lines were drawn on the nearest
street and turned back there instead of going through the station.

They go into tools/data/roads.json.xz as highway=busway (the class for bus-only lanes), with the service roads within 80 m
of them (terminal and station driveways, often without bus tags) as highway=service. Where one ends within 3 m of a point of
the road file without touching it (the file is an older snapshot: points have moved a little since), it is extended to
that point so the two join.

Usage: python3 -I add_busroads.py [overpass.json]   (without a file, queries Overpass)
"""
import json, lzma, math, os, sys, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__)); ROADS = os.path.join(HERE, "data", "roads.json.xz")
NOT = "^(footway|path|cycleway|steps|pedestrian|platform|corridor|construction|proposed|bus_stop)$"
Q = (f'[out:json][timeout:180][bbox:-25.75,-49.50,-25.25,-49.05];('
     f'way["highway"]["highway"!~"{NOT}"]["bus"~"yes|designated"];'
     f'way["highway"]["highway"!~"{NOT}"]["psv"~"yes|designated"];'
     f'way["highway"="service"]["name"~"Canaleta|Terminal|Estação",i];)->.b;'
     f'(.b;way(around.b:80)["highway"="service"]["service"!~"parking_aisle|drive-through"]["access"!~"private"];);out tags geom;')
URL = "https://maps.mail.ru/osm/tools/overpass/api/interpreter"

def main():
    if len(sys.argv) > 1: src = json.load(open(sys.argv[1]))
    else:
        req = urllib.request.Request(URL, data=urllib.parse.urlencode({"data": Q}).encode(), headers={"User-Agent": "rota-curitiba"})
        src = json.load(urllib.request.urlopen(req, timeout=300))
    R = json.load(lzma.open(ROADS)); have = {e["id"] for e in R["elements"] if e.get("type") == "way"}
    key = lambda p: (round(p["lat"] * 1e6), round(p["lon"] * 1e6))   # as netpaths.py joins points
    pts = {}; grid = {}
    for e in R["elements"]:
        if e.get("type") != "way": continue
        for p in e["geometry"]:
            k = key(p); pts[k] = p; grid.setdefault((k[0] // 30, k[1] // 30), []).append(k)
    def join(p):
        """the old file's point within 3 m of p, if p itself is not one of its points"""
        k = key(p)
        if k in pts: return None
        best = None
        for i in (-1, 0, 1):
            for j in (-1, 0, 1):
                for q in grid.get((k[0] // 30 + i, k[1] // 30 + j), ()):
                    d = math.hypot((q[0] - k[0]) * 0.1105, (q[1] - k[1]) * 0.1005)   # metres (1e-6 degree)
                    if d <= 3 and (best is None or d < best[0]): best = (d, q)
        return pts[best[1]] if best else None
    add = []; joined = 0
    for e in src["elements"]:
        t = e.get("tags", {})
        if e.get("type") != "way" or e["id"] in have or t.get("highway") in (None, "bus_stop"): continue
        if t.get("access") not in ("no", "private", "destination", None) or t.get("service") == "emergency_access": continue
        bus = t.get("bus", "") + t.get("psv", "") + t.get("bus:lanes:forward", "") + t.get("bus:lanes", "")
        busonly = t.get("highway") == "busway" or "designated" in bus or "yes" in bus or "Canaleta" in t.get("name", "") \
                  or "Terminal" in t.get("name", "")
        add.append({"type": "way", "id": e["id"], "tags": {"highway": "busway" if busonly else "service"},
                    "geometry": [{"lat": round(p["lat"], 7), "lon": round(p["lon"], 7)} for p in e["geometry"]]})
        g = add[-1]["geometry"]
        for end in (0, -1):
            q = join(g[end])
            if q: (g.insert(0, dict(q)) if end == 0 else g.append(dict(q))); joined += 1
    R["elements"] += add
    with lzma.open(ROADS, "wt", preset=9) as f: json.dump(R, f, separators=(",", ":"))
    print("added", len(add), "bus-only roads,", joined, "ends joined to streets that had moved")

if __name__ == "__main__":
    main()
