"""Streets + footpaths (OSM 'out geom' exports with node ids) + elevation -> walk.json.
Each edge gets a walking cost in each direction, in 'flat metres': length (stairs x1.6) plus
walking speed changing with the slope (Tobler's hiking function, from a 30 m elevation model).
Usage: python3 -I walk2.py streets.json footpaths.json demdir out.json"""
import json, math, sys, collections, os
import numpy as np
from PIL import Image
streets, foot, demdir, out = sys.argv[1:5]
LAT0, LON0 = -25.4296, -49.2713
KX, KY = 111320*math.cos(math.radians(LAT0)), 110540
# ---------- elevation (Terrarium tiles, zoom 14) ----------
Z = 14; tiles = {}
for f in os.listdir(demdir):
    if f.endswith('.png'): x, y = map(int, f[:-4].split('_')); tiles[(x, y)] = f
xs = sorted({k[0] for k in tiles}); ys = sorted({k[1] for k in tiles})
X0, Y0 = xs[0], ys[0]; Wt, Ht = xs[-1]-xs[0]+1, ys[-1]-ys[0]+1          # tiles need not form a full rectangle
dem = np.full((Ht*256, Wt*256), np.nan, np.float32)                   # missing tile: unknown height (treated as flat)
for (x, y), f in tiles.items():
    a = np.asarray(Image.open(os.path.join(demdir, f)).convert('RGB'), np.float32)
    dem[(y-Y0)*256:(y-Y0+1)*256, (x-X0)*256:(x-X0+1)*256] = a[:, :, 0]*256 + a[:, :, 1] + a[:, :, 2]/256 - 32768
def elev(lat, lon):
    n = 2**Z; px = ((lon+180)/360*n - X0)*256
    r = math.radians(lat); py = ((1-math.log(math.tan(r)+1/math.cos(r))/math.pi)/2*n - Y0)*256
    i, j = int(py), int(px)
    if not (0 <= i < dem.shape[0]-1 and 0 <= j < dem.shape[1]-1): return None
    fy, fx = py-i, px-j
    v = (dem[i, j]*(1-fx)*(1-fy) + dem[i, j+1]*fx*(1-fy) + dem[i+1, j]*(1-fx)*fy + dem[i+1, j+1]*fx*fy)
    return None if v != v else float(v)
def toll(x, y): return LAT0 + y/KY, LON0 + x/KX
# ---------- ways ----------
NOWALK = {"motorway", "motorway_link"}
FOOT = {"footway", "pedestrian", "path", "steps", "corridor", "cycleway", "service"}
ways = []
for e in json.load(open(streets, encoding="utf-8"))["elements"]:
    t = e.get("tags", {})
    if e.get("type") == "way" and t.get("highway") and t["highway"] not in NOWALK and e.get("nodes") and t.get("foot") not in ("no",): ways.append(e)
nstreet = len(ways); areas = []
for e in json.load(open(foot, encoding="utf-8"))["elements"]:
    t = e.get("tags", {})
    if e.get("type") != "way" or not e.get("nodes"): continue
    closed = e["nodes"][0] == e["nodes"][-1]
    if closed and (t.get("area") == "yes" or t.get("place") == "square" or t.get("highway") == "pedestrian"): areas.append(e)
    if t.get("highway") in FOOT or t.get("place") == "square": ways.append(e)
print("street ways", nstreet, "footpath ways", len(ways)-nstreet, "areas", len(areas))
use = collections.Counter(); xy = {}
for w in ways:
    for k, (n, g) in enumerate(zip(w["nodes"], w["geometry"])):
        if not g: continue
        use[n] += 1 if 0 < k < len(w["nodes"])-1 else 2
        xy[n] = ((g["lon"]-LON0)*KX, (g["lat"]-LAT0)*KY)
def dp(pts, tol=3):
    if len(pts) < 3: return pts
    keep = [0]*len(pts); keep[0] = keep[-1] = 1; st = [(0, len(pts)-1)]
    while st:
        i, j = st.pop(); (x1, y1), (x2, y2) = pts[i], pts[j]; dx, dy = x2-x1, y2-y1; L = math.hypot(dx, dy)
        bi, bd = -1, tol
        for k in range(i+1, j):
            x, y = pts[k]; d = abs(dy*x-dx*y+x2*y1-y2*x1)/L if L else math.hypot(x-x1, y-y1)
            if d > bd: bi, bd = k, d
        if bi >= 0: keep[bi] = 1; st += [(i, bi), (bi, j)]
    return [p for p, k in zip(pts, keep) if k]
def tob(g):   # time factor for slope g (rise/run) relative to flat ground, Tobler's hiking function
    return max(0.85, math.exp(3.5*(abs(g+0.05)-0.05)))
def slope_cost(seg):
    """walking cost (flat metres) both ways: heights every ~40 m, pieces cut where the height changed by 1.5 m (filters map noise)"""
    pts = []
    for (ax, ay), (bx, by) in zip(seg, seg[1:]):
        n = max(1, int(math.hypot(bx-ax, by-ay)//40))
        for i in range(n): pts.append((ax+(bx-ax)*i/n, ay+(by-ay)*i/n))
    pts.append(seg[-1])
    L = sum(math.dist(pts[i], pts[i+1]) for i in range(len(pts)-1))
    h = [elev(*toll(x, y)) for x, y in pts]
    if any(v is None for v in h): return L, L
    cf = cb = 0.0; ref = 0; done = 0.0; acc = 0.0
    for i in range(1, len(h)):
        acc += math.dist(pts[i], pts[i-1])
        if abs(h[i]-h[ref]) >= 1.5 or i == len(h)-1:
            g = (h[i]-h[ref])/max(acc, 1); cf += acc*tob(g); cb += acc*tob(-g); ref = i; acc = 0.0
    return cf, cb
nid = {}; N = []
def node(n):
    if n not in nid: nid[n] = len(N); N.append(xy[n])
    return nid[n]
E = []; G = []; C = []; seen = set()
def add(a, b, seg, stairs=False):
    L = sum(math.dist(seg[i], seg[i+1]) for i in range(len(seg)-1))
    key = (min(a, b), max(a, b), round(L))
    if a == b or key in seen: return
    seen.add(key)
    inner = dp(seg)[1:-1]; ax, ay = round(N[a][0]), round(N[a][1]); enc = []; px, py = ax, ay
    for x, y in inner:
        X, Y = round(x), round(y); enc += [X-px, Y-py]; px, py = X, Y
    f = 1.6 if stairs else 1.0; cf, cb = slope_cost(seg); cf *= f; cb *= f
    E.extend([a, b, round(L)]); G.append(enc); C.extend([round(cf), round(cb)])
for w in ways:
    ns = [n for n, g in zip(w["nodes"], w["geometry"]) if g]; start = 0; stairs = w.get("tags", {}).get("highway") == "steps"
    for k in range(1, len(ns)):
        if use[ns[k]] >= 2 or k == len(ns)-1:
            add(node(ns[start]), node(ns[k]), [xy[n] for n in ns[start:k+1]], stairs); start = k
# squares and pedestrian areas: walk straight across between the places where paths meet them
def inside(poly, x, y):
    c = False
    for i in range(len(poly)):
        (x1, y1), (x2, y2) = poly[i], poly[i-1]
        if (y1 > y) != (y2 > y) and x < (x2-x1)*(y-y1)/(y2-y1)+x1: c = not c
    return c
across = 0
for a in areas:
    poly = [xy[n] for n in a["nodes"] if n in xy]
    if len(poly) < 4: continue
    gates = [n for n in dict.fromkeys(a["nodes"]) if use[n] >= 2 and n in nid]
    if len(gates) > 30: gates = gates[:30]
    for i in range(len(gates)):
        for j in range(i+1, len(gates)):
            p, q = xy[gates[i]], xy[gates[j]]
            if math.dist(p, q) < 15: continue
            mids = [(p[0]+(q[0]-p[0])*t, p[1]+(q[1]-p[1])*t) for t in (0.25, 0.5, 0.75)]
            if all(inside(poly, *m) for m in mids): add(nid[gates[i]], nid[gates[j]], [p, q]); across += 1
nodes = [v for x, y in N for v in (round(x), round(y))]
json.dump({"n": nodes, "e": E, "g": G, "c": C}, open(out, "w"), separators=(",", ":"))
print("nodes", len(N), "edges", len(E)//3, "across squares", across, "hilly edges", sum(1 for i in range(0, len(C), 2) if C[i] > E[i//2*3+2]*1.15+5))
