"""Give every bus pattern a path that follows the streets, and group shared streets into chains.

Each pattern is routed stop to stop on the OpenStreetMap road graph. The (snapped) URBS shape of the
line guides the search: roads along the shape are cheap, other roads cost more, so a good shape is
followed exactly and a crude one (straight lines across blocks) is replaced by the real streets.

Output, added to data.json:
  net.c   chains: delta-encoded polylines (metres) between junctions; shared by all lines that use them
  net.sp  per stop: its position on the street ([x, y]) or 0
  pats[i][6]  the pattern's path as signed chain refs (k+1 forward, -(k+1) backward)
  pats[i][7]  for each stop, the index in [6] where the path from that stop starts
The raw shapes are dropped afterwards (the app no longer needs them).

Usage: python3 -I netpaths.py <roads.json> <data.json>
"""
import json, math, sys, heapq, collections, time

osmf, dataf = sys.argv[1], sys.argv[2]
LAT0, LON0 = -25.4296, -49.2713
KX, KY = 111320 * math.cos(math.radians(LAT0)), 110540
t0 = time.time()
d = json.load(open(dataf, encoding="utf-8"))
routes, stops, pats = d["routes"], d["stops"], d["pats"]
NS = len(stops["n"])
SX = [(stops["lo"][i] / 1e5 - LON0) * KX for i in range(NS)]
SY = [(stops["la"][i] / 1e5 - LAT0) * KY for i in range(NS)]

# ---------------- road graph ----------------
CLASS = {"motorway": 1, "trunk": 1, "primary": 1, "secondary": 1, "tertiary": 1, "unclassified": 1.1, "residential": 1.15,
         "motorway_link": 1, "trunk_link": 1, "primary_link": 1, "secondary_link": 1, "tertiary_link": 1, "living_street": 2.5,
         "busway": 0.95,                              # dedicated bus lanes (canaletas): express lines run on them
         "service": 2.5, "track": 3}                  # campus and terminal roads some lines use (added around those lines only)
nid = {}; NX = []; NY = []
def node(lat, lon):
    k = (round(lat * 1e6), round(lon * 1e6))   # 6 decimals (~10 cm): OSM extracts mix 6- and 7-decimal coordinates for the same junction
    i = nid.get(k)
    if i is None:
        i = nid[k] = len(NX); NX.append((lon - LON0) * KX); NY.append((lat - LAT0) * KY)
    return i
EU, EV, EF = [], [], []          # edges: endpoints, class factor
for e in json.load(open(osmf, encoding="utf-8"))["elements"]:
    hw = e.get("tags", {}).get("highway")
    if e.get("type") != "way" or hw not in CLASS: continue
    g = [node(p["lat"], p["lon"]) for p in e["geometry"]]
    for a, b in zip(g, g[1:]):
        if a != b: EU.append(a); EV.append(b); EF.append(CLASS[hw])
print("roads:", len(NX), "nodes", len(EU), "edges", round(time.time() - t0, 1), "s")

# grid over edges
C = 60
egrid = collections.defaultdict(list)
def ecells(i):
    ax, ay, bx, by = NX[EU[i]], NY[EU[i]], NX[EV[i]], NY[EV[i]]
    for gx in range(int(min(ax, bx) // C), int(max(ax, bx) // C) + 1):
        for gy in range(int(min(ay, by) // C), int(max(ay, by) // C) + 1): yield gx, gy
for i in range(len(EU)):
    for c in ecells(i): egrid[c].append(i)
def proj(i, x, y):
    ax, ay, bx, by = NX[EU[i]], NY[EU[i]], NX[EV[i]], NY[EV[i]]
    vx, vy = bx - ax, by - ay; L = vx * vx + vy * vy or 1e-9
    t = max(0.0, min(1.0, ((x - ax) * vx + (y - ay) * vy) / L))
    return math.hypot(ax + t * vx - x, ay + t * vy - y), t
def near_edges(x, y, r):
    seen = set(); out = []
    for gx in range(int((x - r) // C), int((x + r) // C) + 1):
        for gy in range(int((y - r) // C), int((y + r) // C) + 1):
            for i in egrid.get((gx, gy), ()):
                if i in seen: continue
                seen.add(i); dd, t = proj(i, x, y)
                if dd <= r: out.append((dd, i, t))
    return sorted(out)

# ---------------- which roads each line's shape uses ----------------
def decode(enc):
    x = y = 0; out = []
    for k in range(0, len(enc), 2): x += enc[k]; y += enc[k + 1]; out.append((x, y))
    return out
onshape = collections.defaultdict(set)      # route -> edge ids along its shape
for ri, enc in d.get("shapes", []):
    pts = decode(enc)
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        L = math.hypot(bx - ax, by - ay); n = max(1, int(L // 10)); hd = math.atan2(by - ay, bx - ax)
        for k in range(n + 1):
            x, y = ax + (bx - ax) * k / n, ay + (by - ay) * k / n
            for dd, i, t in near_edges(x, y, 14):
                ea = math.atan2(NY[EV[i]] - NY[EU[i]], NX[EV[i]] - NX[EU[i]])
                if abs(math.sin(ea - hd)) < 0.5: onshape[ri].add(i)
print("shape roads:", round(time.time() - t0, 1), "s")

# ---------------- put the stops on the streets (split edges there) ----------------
stop_routes = collections.defaultdict(set)
for P in pats:
    for s in P[2]: stop_routes[s].add(P[0])
splits = collections.defaultdict(list)       # edge -> [(t, stop)]
snode = {}
for s in stop_routes:
    best = None
    for dd, i, t in near_edges(SX[s], SY[s], 150):
        on = any(i in onshape[r] for r in stop_routes[s])
        sc = dd + (0 if on else 20) + max(0, dd - 50) * 2   # far from the street: strongly prefer the nearest one
        if best is None or sc < best[0]: best = (sc, i, t)
    if best: splits[best[1]].append((best[2], s))
# rebuild edge list with stop nodes inserted
nEU, nEV, nEF = [], [], []
for i in range(len(EU)):
    if i not in splits:
        nEU.append(EU[i]); nEV.append(EV[i]); nEF.append(EF[i]); continue
    a, b = EU[i], EV[i]; prev = a
    for t, s in sorted(splits[i]):
        k = len(NX); NX.append(NX[a] + (NX[b] - NX[a]) * t); NY.append(NY[a] + (NY[b] - NY[a]) * t); snode[s] = k
        nEU.append(prev); nEV.append(k); nEF.append(EF[i]); prev = k
    nEU.append(prev); nEV.append(b); nEF.append(EF[i])
# edges inherit "on shape" from the edge they were cut from
orig = []
for i in range(len(EU)):
    orig += [i] * (len(splits[i]) + 1 if i in splits else 1)
EU, EV, EF = nEU, nEV, nEF
# stops too far from any road: their own node, joined straight to the nearest road node
for s in stop_routes:
    if s in snode: continue
    k = len(NX); NX.append(SX[s]); NY.append(SY[s]); snode[s] = k
    nb = near_edges(SX[s], SY[s], 400)
    if nb:
        i = nb[0][1]
        for j in (EU[i], EV[i]): EU.append(k); EV.append(j); EF.append(1.5); orig.append(-1)
adj = collections.defaultdict(list)
ELEN = [math.hypot(NX[EU[i]] - NX[EV[i]], NY[EU[i]] - NY[EV[i]]) for i in range(len(EU))]
for i in range(len(EU)): adj[EU[i]].append(i); adj[EV[i]].append(i)
print("stops placed:", len(snode), round(time.time() - t0, 1), "s")

# ---------------- route each pattern ----------------
OFF = 2.4                                    # roads away from the line's shape cost this much more
def route(ri, a, b):
    if a == b: return []
    on = onshape.get(ri, ())
    lim = 4 * math.hypot(NX[a] - NX[b], NY[a] - NY[b]) + 1500
    dist = {a: 0.0}; prev = {}; pq = [(0.0, a)]
    while pq:
        dv, v = heapq.heappop(pq)
        if v == b: break
        if dv > dist.get(v, 1e18) or dv > lim * OFF: continue
        for e in adj[v]:
            w = EV[e] if EU[e] == v else EU[e]
            c = ELEN[e] * EF[e] * (1 if (orig[e] >= 0 and orig[e] in on) else OFF)
            nd = dv + c
            if nd < dist.get(w, 1e18): dist[w] = nd; prev[w] = (v, e); heapq.heappush(pq, (nd, w))
    if b not in prev: return None
    out = []; v = b
    while v != a: pv, e = prev[v]; out.append(e); v = pv
    return out[::-1]
SHAPES = collections.defaultdict(list)
for ri, enc in d.get("shapes", []): SHAPES[ri].append(decode(enc))
def shape_part(ri, ax, ay, bx, by):
    best = None
    for sh in SHAPES.get(ri, ()):
        ia = min(range(len(sh)), key=lambda i: math.hypot(sh[i][0] - ax, sh[i][1] - ay))
        da = math.hypot(sh[ia][0] - ax, sh[ia][1] - ay)
        rest = range(ia, len(sh))
        ib = min(rest, key=lambda i: math.hypot(sh[i][0] - bx, sh[i][1] - by))
        db = math.hypot(sh[ib][0] - bx, sh[ib][1] - by)
        if da < 200 and db < 200 and (best is None or da + db < best[0]): best = (da + db, sh[ia:ib + 1])
    return [p for p in best[1]] if best else []
cache = {}; fails = 0
pat_edges = []                               # per pattern: list of (edge, forward?) and stop offsets
virt = []                                    # straight fallback edges (when no road path)
for P in pats:
    ri, S = P[0], P[2]; seq = []; sidx = []; cur = snode[S[0]]
    for k in range(len(S)):
        sidx.append(len(seq))
        if k == len(S) - 1: break
        a, b = snode[S[k]], snode[S[k + 1]]
        key = (ri, a, b)
        if key not in cache: cache[key] = route(ri, a, b)
        r = cache[key]
        if r is None:                       # no road path (outside the mapped streets): follow the URBS shape instead
            fails += 1; pts = shape_part(ri, NX[a], NY[a], NX[b], NY[b]); r = []; v = a
            for q in pts + [None]:
                if q is None: w = b
                else: w = len(NX); NX.append(q[0]); NY.append(q[1])
                e = len(EU); EU.append(v); EV.append(w); EF.append(1); ELEN.append(math.hypot(NX[v] - NX[w], NY[v] - NY[w])); orig.append(-1)
                r.append(e); v = w
            cache[key] = r
        v = a
        for e in r:
            fwd = EU[e] == v; seq.append((e, fwd)); v = EV[e] if fwd else EU[e]
    pat_edges.append((seq, sidx))
print("routed", len(pats), "patterns,", len(cache), "stop pairs,", fails, "without a road path", round(time.time() - t0, 1), "s")

# ---------------- chains: maximal runs of used road between junctions and stops ----------------
used = set(e for seq, _ in pat_edges for e, _ in seq)
deg = collections.Counter()
for e in used: deg[EU[e]] += 1; deg[EV[e]] += 1
stopnodes = set(snode.values())
junction = lambda v: deg[v] != 2 or v in stopnodes
uadj = collections.defaultdict(list)
for e in used: uadj[EU[e]].append(e); uadj[EV[e]].append(e)
chain_of = {}                               # edge -> (chain, forward relative to chain)
chains = []
def walk(start, e0):
    nodes = [start]; edges = []; v = start; e = e0
    while True:
        w = EV[e] if EU[e] == v else EU[e]
        edges.append((e, EU[e] == v)); nodes.append(w); v = w
        if junction(v) or w == start: break
        nxt = [x for x in uadj[v] if x != e]
        if not nxt: break
        e = nxt[0]
    return nodes, edges
for e in sorted(used):
    if e in chain_of: continue
    # start the walk from a junction end of this run
    v = EU[e]; ee = e; guard = 0
    while not junction(v) and guard < 100000:
        nxt = [x for x in uadj[v] if x != ee]
        if not nxt: break
        ee = nxt[0]; v = EV[ee] if EU[ee] == v else EU[ee]; guard += 1
        if ee == e: break
    nodes, edges = walk(v, ee)
    ci = len(chains); chains.append(nodes)
    for x, fwd in edges: chain_of[x] = (ci, fwd)

def dp(pts, tol=2.0):
    if len(pts) < 3: return pts
    keep = [0] * len(pts); keep[0] = keep[-1] = 1; st = [(0, len(pts) - 1)]
    while st:
        i, j = st.pop(); (x1, y1), (x2, y2) = pts[i], pts[j]; dx, dy = x2 - x1, y2 - y1; L = math.hypot(dx, dy)
        bi, bd = -1, tol
        for k in range(i + 1, j):
            x, y = pts[k]; dd = abs(dy * x - dx * y + x2 * y1 - y2 * x1) / L if L else math.hypot(x - x1, y - y1)
            if dd > bd: bi, bd = k, dd
        if bi >= 0: keep[bi] = 1; st += [(i, bi), (bi, j)]
    return [p for p, k in zip(pts, keep) if k]
enc_chains = []
for nodes in chains:
    pts = dp([(NX[v], NY[v]) for v in nodes])
    out = []; px = py = 0
    for x, y in pts:
        X, Y = round(x), round(y); out += [X - px, Y - py]; px, py = X, Y
    enc_chains.append(out)

bad = 0
for P, (seq, sidx) in zip(pats, pat_edges):
    refs = []; ridx = []; pos_map = []
    for e, fwd in seq:
        ci, cf = chain_of[e]; dirf = (fwd == cf); r = (ci + 1) if dirf else -(ci + 1)
        pos_map.append(len(refs) if (not refs or refs[-1] != r) else len(refs) - 1)
        if not refs or refs[-1] != r: refs.append(r)
    for k in sidx:
        ridx.append(pos_map[k] if k < len(pos_map) else len(refs))
    P[6:] = [refs, ridx]

sp = [0] * NS
for s, k in snode.items(): sp[s] = [round(NX[k]), round(NY[k])]
d["net"] = {"c": enc_chains, "sp": sp}
d.pop("shapes", None)
json.dump(d, open(dataf, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
print("chains:", len(chains), "done in", round(time.time() - t0, 1), "s")
