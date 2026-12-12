"""Give every bus pattern a path that follows the streets, and group shared streets into chains.

Each pattern is routed stop to stop on the OpenStreetMap road graph. The (snapped) URBS shape of the
line guides the search: roads along the shape are cheap, other roads cost more, so a good shape is
followed exactly and a crude one (straight lines across blocks) is replaced by the real streets.

Output, added to data.json:
  net.c   chains: delta-encoded polylines (metres) between junctions; shared by all lines that use them
  net.sp  per stop: its position on the street ([x, y]) or 0
  pats[i][6]  the pattern's path as signed chain refs (k+1 forward, -(k+1) backward)
  pats[i][7]  for each stop, the index in [6] where the path from that stop starts
  pats[i][8]  (only when there are some) positions of stops the buses have not passed in the last days: a detour
The raw shapes are dropped afterwards (the app no longer needs them).

With the GPS file of tools/gpsroads.py, a line is drawn along the streets its buses actually drove in the last days (road
works detours included), and stops they no longer pass are listed in pats[i][8].

Usage: python3 -I netpaths.py <roads.json> <data.json> [gps.json]
"""
import json, math, sys, heapq, collections, time

osmf, dataf = sys.argv[1], sys.argv[2]; gpsf = sys.argv[3] if len(sys.argv) > 3 else None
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

# ---------------- which roads each line's buses drove, and in which direction (GPS of the last days) ----------------
GC = 20                                      # cell size of gpsroads.py
gcells = {}                                  # route -> {cell: [passes per heading sector 0-7, unknown]}
ongps = collections.defaultdict(set)         # route -> (edge, forward) the buses drove along, in that direction
if gpsf:
    G = json.load(open(gpsf))
    by_code = collections.defaultdict(list)
    for ri, r in enumerate(routes): by_code[r[0]].append(ri)
    for code, a in G.items():
        cells = {}
        for k in range(0, len(a), 4): cells.setdefault((a[k], a[k + 1]), [0] * 9)[a[k + 2]] += a[k + 3]
        if len(cells) < 150: continue          # too little to go on (a line that hardly ran)
        for ri in by_code.get(code, ()): gcells[ri] = cells
    def driven(cells, x, y, sec):
        """passes near (x, y) heading within ±45° of sector sec"""
        cx, cy = round(x / GC), round(y / GC); n = 0
        for i in (-1, 0, 1):
            for j in (-1, 0, 1):
                c = cells.get((cx + i, cy + j))
                if c: n += c[sec] + c[(sec + 1) % 8] + c[(sec - 1) % 8]
        return n >= 2
    done = {}
    for ri, cells in gcells.items():
        if id(cells) in done: ongps[ri] = done[id(cells)]; continue
        cand = set()
        for (cx, cy), c in cells.items():
            if sum(c[:8]) >= 2:
                for dd, i, t in near_edges(cx * GC, cy * GC, 18): cand.add(i)
        on = set()
        for i in cand:
            ax, ay, bx, by = NX[EU[i]], NY[EU[i]], NX[EV[i]], NY[EV[i]]
            L = math.hypot(bx - ax, by - ay)
            if L < 0.5: continue
            sec = int(math.floor((math.atan2(by - ay, bx - ax) + math.pi / 8) / (math.pi / 4))) % 8
            m = max(1, int(L // 8))
            pts = [(ax + (bx - ax) * k / m, ay + (by - ay) * k / m) for k in range(m + 1)]
            for fwd, sc in ((True, sec), (False, (sec + 4) % 8)):
                if sum(driven(cells, x, y, sc) for x, y in pts) >= 0.6 * len(pts): on.add((i, fwd))
        ongps[ri] = done[id(cells)] = on
    print("gps roads:", len(gcells), "routes,", round(time.time() - t0, 1), "s")

# ---------------- put the stops on the streets (split edges there) ----------------
stop_routes = collections.defaultdict(set)
stop_dir = collections.defaultdict(lambda: [0.0, 0.0])   # the buses' direction of travel at each stop (sum of unit vectors)
for P in pats:
    S = P[2]
    for k, s in enumerate(S):
        stop_routes[s].add(P[0])
        p, n = S[max(0, k - 1)], S[min(len(S) - 1, k + 1)]
        dx, dy = SX[n] - SX[p], SY[n] - SY[p]; L = math.hypot(dx, dy)
        if L > 1: stop_dir[s][0] += dx / L; stop_dir[s][1] += dy / L
splits = collections.defaultdict(list)       # edge -> [(t, stop)]
snode = {}
for s in stop_routes:
    best = None
    hx, hy = stop_dir[s]; hl = math.hypot(hx, hy)
    groutes = [r for r in stop_routes[s] if r in gcells]
    for dd, i, t in near_edges(SX[s], SY[s], 150):
        on = any(i in onshape[r] for r in stop_routes[s])
        sc = dd + (0 if on else 20) + max(0, dd - 50) * 2   # far from the street: strongly prefer the nearest one
        if groutes and hl > 0.8:             # divided roads: the carriageway the buses drive in their direction here
            ex, ey = NX[EV[i]] - NX[EU[i]], NY[EV[i]] - NY[EU[i]]; el = math.hypot(ex, ey) or 1
            dot = (ex * hx + ey * hy) / (el * hl)
            ok = any((dot > 0.5 and (i, True) in ongps[r]) or (dot < -0.5 and (i, False) in ongps[r]) for r in groutes)
            sc += 0 if ok else 25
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
GOFF = 6.0                                   # roads the line's buses did not drive in the last days cost this much more
GREV = 12.0                                  # roads they drove only the other way (one-way streets, the other direction)
def route(ri, a, b, shape=False, back=None):
    """cheapest street path from node a to node b; shape: guided by the URBS shape even when there is GPS; back: the
    edge the bus arrived on, not to be driven back along (the GPS of a line's two directions makes a U-turn look driven)"""
    if a == b: return []
    gps = ri in gcells and not shape
    on = ongps[ri] if gps else onshape.get(ri, ())
    off = GOFF if gps else OFF
    lim = 4 * math.hypot(NX[a] - NX[b], NY[a] - NY[b]) + 1500
    dist = {a: 0.0}; prev = {}; pq = [(0.0, a)]
    while pq:
        dv, v = heapq.heappop(pq)
        if v == b: break
        if dv > dist.get(v, 1e18) or dv > lim * off: continue
        for e in adj[v]:
            if v == a and e == back: continue
            w = EV[e] if EU[e] == v else EU[e]
            if gps:
                fwd = EU[e] == v; good = orig[e] >= 0 and (orig[e], fwd) in on      # driven in this direction
                # streets the buses drove cost their length, whatever their class
                f = 1 / EF[e] if good else GREV if (orig[e] >= 0 and (orig[e], not fwd) in on) else off
            else: f = 1 if (orig[e] >= 0 and orig[e] in on) else off
            c = ELEN[e] * EF[e] * f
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
def undriven(cells, r):
    """metres of the path the buses did not drive (either way, within ~30 m)"""
    tot = hit = 0.0
    for e in r:
        ax, ay, bx, by = NX[EU[e]], NY[EU[e]], NX[EV[e]], NY[EV[e]]; L = ELEN[e]; m = max(1, int(L // 10))
        for k in range(m):
            x, y = ax + (bx - ax) * (k + .5) / m, ay + (by - ay) * (k + .5) / m; cx, cy = round(x / GC), round(y / GC)
            if sum(sum(cells.get((cx + i, cy + j), ())) for i in (-1, 0, 1) for j in (-1, 0, 1)) >= 2: hit += L / m
            tot += L / m
    return tot - hit
cache = {}; fails = 0
pat_edges = []                               # per pattern: list of (edge, forward?) and stop offsets
virt = []                                    # straight fallback edges (when no road path)
def skipped(P):
    """stops this pattern's buses have not passed in the last days (no GPS within ~38 m), for a pattern that runs often on
    weekdays and whose buses did pass the stops before and after: a detour. Terminals at the ends are never skipped."""
    ri, S = P[0], P[2]; cells = gcells.get(ri)
    if not cells or len(S) < 3: return []
    tt = P[5].get("u") or []; A = len(P[4]) or 1
    if len(tt) // A < 8: return []
    def near(x, y, secs):                    # 2+ passes within 38 m, heading this pattern's way (not the line's other direction)
        cx, cy = round(x / GC), round(y / GC); n = 0
        for i in (-2, -1, 0, 1, 2):
            for j in (-2, -1, 0, 1, 2):
                c = cells.get((cx + i, cy + j))
                if c and math.hypot((cx + i) * GC - x, (cy + j) * GC - y) <= 38: n += sum(c[q] for q in secs)
        return n >= 2
    def served(k):                           # near the stop, or near its place on the street
        s = S[k]; p, q = S[max(0, k - 1)], S[min(len(S) - 1, k + 1)]
        dx, dy = SX[q] - SX[p], SY[q] - SY[p]
        ax_, ay_, bx_, by_ = SX[s] - SX[p], SY[s] - SY[p], SX[q] - SX[s], SY[q] - SY[s]
        la, lb = math.hypot(ax_, ay_), math.hypot(bx_, by_)
        # the direction of travel is clear only on a fairly straight run between close stops (not on loops, near terminals)
        clear = 30 < la < 600 and 30 < lb < 600 and (ax_ * bx_ + ay_ * by_) / (la * lb) > 0.5
        if not clear: secs = range(9)
        else:
            sec = int(math.floor((math.atan2(dy, dx) + math.pi / 8) / (math.pi / 4))) % 8
            secs = [(sec + d) % 8 for d in (-2, -1, 0, 1, 2)]
        v = snode[s]; return near(SX[s], SY[s], secs) or near(NX[v], NY[v], secs)
    ok = [served(k) for k in range(len(S))]
    if not ok[0] or not ok[-1] or sum(ok) < 0.6 * len(S): return []   # the pattern itself hardly ran
    return [k for k in range(1, len(S) - 1) if not ok[k]]
nskip = 0
for P in pats:
    ri, S = P[0], P[2]; seq = []; sidx = []; cur = snode[S[0]]
    sk = set(skipped(P)); nskip += len(sk)
    P.append(sorted(sk))                     # temporarily at the end; moved to [8] below
    for k in range(len(S)):
        sidx.append(len(seq))
        if k == len(S) - 1: break
        if k in sk: continue                 # the path goes from the last served stop to the next one
        k2 = k + 1
        while k2 in sk: k2 += 1
        a, b = snode[S[k]], snode[S[k2]]
        key = (ri, a, b, seq[-1][0] if seq else None)
        if key not in cache:
            plen = lambda r: sum(ELEN[e] for e in r)
            r = route(ri, a, b, shape=True)
            # the buses did not drive the shape's path (a detour, or a shape across blocks): the streets they drove instead,
            # unless that is far longer (a GPS artefact)
            if ri in gcells and (r is None or undriven(gcells[ri], r) > 80):
                u0 = undriven(gcells[ri], r) if r is not None else 1e9
                ok = lambda rg: rg is not None and undriven(gcells[ri], rg) <= u0 - 50 and (
                    r is None or plen(rg) <= 1.5 * plen(r) + 300 or (undriven(gcells[ri], rg) < 30 and plen(rg) <= 3 * plen(r) + 500))
                for rg in (route(ri, a, b, back=seq[-1][0] if seq else None), route(ri, a, b)):
                    if ok(rg): r = rg; break
            # a bus does not turn around on the spot at a stop: when the path goes straight back the way it came, go
            # round instead (a station or terminal loop, a block) if that is at most 250 m longer and, with GPS, the buses drove it
            if r and seq and r[0] == seq[-1][0]:
                for sh in (True, False):
                    rb = route(ri, a, b, shape=sh, back=seq[-1][0])
                    if rb and plen(rb) <= plen(r) + 250 and (ri not in gcells or undriven(gcells[ri], rb) <= undriven(gcells[ri], r) + 20):
                        r = rb; break
            cache[key] = r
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
print("routed", len(pats), "patterns,", len(cache), "stop pairs,", fails, "without a road path,", nskip, "stops skipped by detours", round(time.time() - t0, 1), "s")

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
    sk = P[-1]
    P[6:] = [refs, ridx] + ([sk] if sk else [])

sp = [0] * NS
for s, k in snode.items(): sp[s] = [round(NX[k]), round(NY[k])]
d["net"] = {"c": enc_chains, "sp": sp}
d.pop("shapes", None)
json.dump(d, open(dataf, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
print("chains:", len(chains), "done in", round(time.time() - t0, 1), "s")
