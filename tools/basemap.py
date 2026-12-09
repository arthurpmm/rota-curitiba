"""Overpass 'out geom' export -> compact basemap.json (classes of delta-encoded metre coordinates + road labels)."""
import json, math, sys, collections
src, out = sys.argv[1], sys.argv[2]
LAT0, LON0 = -25.4296, -49.2713
KX, KY = 111320*math.cos(math.radians(LAT0)), 110540
def cls(t):
    h = t.get("highway")
    if h:
        h = h.replace("_link", "")
        if h in ("motorway", "trunk", "primary"): return 0
        if h == "secondary": return 1
        if h == "tertiary": return 2
        if h in ("residential", "unclassified", "living_street", "pedestrian"): return 3
        return None
    w = t.get("waterway")
    if w in ("river", "canal"): return 4
    if w == "stream": return 5
    if t.get("natural") == "water": return 6
    if t.get("leisure") in ("park", "garden", "nature_reserve") or t.get("landuse") == "grass": return 7
    if t.get("natural") == "wood" or t.get("landuse") == "forest": return 8
    if t.get("landuse") == "cemetery": return 9
    return None
TOL = {0: 4, 1: 4, 2: 4, 3: 5, 4: 6, 5: 8, 6: 5, 7: 6, 8: 8, 9: 6}
def dp(pts, tol):
    if len(pts) < 3: return pts
    keep = [0]*len(pts); keep[0] = keep[-1] = 1; st = [(0, len(pts)-1)]
    while st:
        i, j = st.pop(); (x1, y1), (x2, y2) = pts[i], pts[j]; dx, dy = x2-x1, y2-y1; L = math.hypot(dx, dy)
        bi, bd = -1, tol
        for k in range(i+1, j):
            x, y = pts[k]
            d = abs(dy*x - dx*y + x2*y1 - y2*x1)/L if L > 0 else math.hypot(x-x1, y-y1)
            if d > bd: bi, bd = k, d
        if bi >= 0: keep[bi] = 1; st += [(i, bi), (bi, j)]
    return [p for p, k in zip(pts, keep) if k]
layers = collections.defaultdict(list); labels = {}
for e in json.load(open(src, encoding="utf-8"))["elements"]:
    g = e.get("geometry"); c = cls(e.get("tags", {}))
    if c in (4, 5) and e.get("tags", {}).get("tunnel"): continue
    if c is None or not g or len(g) < 2: continue
    pts = [((p["lon"]-LON0)*KX, (p["lat"]-LAT0)*KY) for p in g if p]
    pts = dp(pts, TOL[c])
    enc, px, py = [], 0, 0
    for x, y in pts:
        X, Y = round(x), round(y); enc += [X-px, Y-py]; px, py = X, Y
    layers[c].append(enc)
    name = e["tags"].get("name")
    if name and c <= 3 and len(pts) >= 2:
        # label at the middle of the longest segment, one per name per 700 m cell
        best = max(range(len(pts)-1), key=lambda i: math.dist(pts[i], pts[i+1]))
        (x1, y1), (x2, y2) = pts[best], pts[best+1]; L = math.dist(pts[best], pts[best+1])
        if L < 40: continue
        mx, my = (x1+x2)/2, (y1+y2)/2; ang = math.atan2(y2-y1, x2-x1)
        if ang > math.pi/2: ang -= math.pi
        if ang < -math.pi/2: ang += math.pi
        k = (name, int(mx//700), int(my//700))
        if k not in labels or labels[k][4] < L:
            labels[k] = [name, round(mx), round(my), round(ang, 2), round(L), c]
# ---- heal gaps in main roads: OSM sometimes misses a piece of one carriageway. Join two dead ends of the
# same named main road when each points at the other (straight continuation), up to 450 m apart.
ends = collections.defaultdict(list); deg = collections.Counter(); ways = []
for e in json.load(open(src, encoding="utf-8"))["elements"]:
    t = e.get("tags", {}); g = e.get("geometry"); c = cls(t)
    if c is None or c > 3 or not g or len(g) < 2: continue
    pts = [((p["lon"]-LON0)*KX, (p["lat"]-LAT0)*KY) for p in g if p]
    if len(pts) < 2: continue
    for q in (pts[0], pts[-1]): deg[(round(q[0], 1), round(q[1], 1))] += 1
    for q in pts[1:-1]: deg[(round(q[0], 1), round(q[1], 1))] += 2
    ways.append((c, t.get("name"), pts))
# end of a named main road where no other piece of the same road continues
nameEnds = collections.Counter()
for c, name, pts in ways:
    if name:
        for q in (pts[0], pts[-1]): nameEnds[(name, round(q[0], 1), round(q[1], 1))] += 1
byName = collections.defaultdict(list)
for c, name, pts in ways:
    if name: byName[name].append(pts)
def onRoad(name, x, y, r=10):
    for pts in byName[name]:
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            vx, vy = bx-ax, by-ay; L2 = vx*vx+vy*vy or 1e-9; t = max(0, min(1, ((x-ax)*vx+(y-ay)*vy)/L2))
            if math.hypot(ax+t*vx-x, ay+t*vy-y) < r: return True
    return False
dead = []
for c, name, pts in ways:
    if c > 1 or not name: continue
    for a, b in ((pts[0], pts[1]), (pts[-1], pts[-2])):
        if nameEnds[(name, round(a[0], 1), round(a[1], 1))] == 1:
            L = math.dist(a, b) or 1; dead.append((c, name, a, ((a[0]-b[0])/L, (a[1]-b[1])/L)))
added = 0; used = set()
for i, (c1, n1, a1, d1) in enumerate(dead):
    best = None
    for j, (c2, n2, a2, d2) in enumerate(dead):
        if j == i or n2 != n1 or j in used or i in used: continue
        D = math.dist(a1, a2)
        if not 20 < D < 450: continue
        ux, uy = (a2[0]-a1[0])/D, (a2[1]-a1[1])/D
        if d1[0]*ux + d1[1]*uy > 0.95 and -(d2[0]*ux + d2[1]*uy) > 0.95 and (best is None or D < best[0]) and not onRoad(n1, (a1[0]+a2[0])/2, (a1[1]+a2[1])/2): best = (D, j, a2)
    if best:
        used |= {i, best[1]}; X1, Y1, X2, Y2 = round(a1[0]), round(a1[1]), round(best[2][0]), round(best[2][1])
        layers[min(c1, dead[best[1]][0])].append([X1, Y1, X2-X1, Y2-Y1]); added += 1
print("road gaps healed:", added)
lab = [[n, x, y, a, L, c] for n, x, y, a, L, c in labels.values()]
json.dump({"layers": {str(k): v for k, v in layers.items()}, "labels": lab}, open(out, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
print({k: len(v) for k, v in sorted(layers.items())}, "labels", len(lab), "points", sum(len(x)//2 for v in layers.values() for x in v))
