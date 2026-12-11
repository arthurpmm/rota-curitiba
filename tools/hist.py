"""Typical travel times between stops, measured from URBS's daily GPS logs (dadosabertos: YYYY_MM_DD_veiculos.json.xz).

For every bus trip in the logs: when it passed each stop of its pattern. From that, per pattern:
  b      median seconds between consecutive stops (all weekday trips)                     -> the shape of the line
  u/s/d  weekday / Saturday / Sunday: per hour, a factor for each chunk of CH stops       -> traffic at that hour
         [[hour, f0, f1, ...] ...] factors in %, only hours with enough trips
The app uses it for live arrival times: where the bus is now + how long that stretch usually takes at this hour.

Usage: python3 -I hist.py <data.json> <out hist.json> <veiculos.json.xz> [...]
       (a file named YYYY_MM_DD holds the GPS of the day before)
"""
import json, math, sys, os, collections, lzma, shutil, tempfile, statistics, datetime, bisect
import duckdb

LAT0, LON0 = -25.4296, -49.2713
KX, KY = 111320*math.cos(math.radians(LAT0)), 110540
CH = 6                       # stops per traffic chunk
MINTRIPS = 3                 # trips needed for an hour's factors

# URBS runs the Sunday timetable on holidays (same list as the app's holidayName)
FIXED_HOL = {"01-01", "04-21", "05-01", "09-07", "09-08", "10-12", "11-02", "11-15", "11-20", "12-25"}
def easter(y):
    a = y % 19; b, c = divmod(y, 100); d, e = divmod(b, 4); f = (b + 8) // 25; g = (b - f + 1) // 3
    h = (19*a + b - d - g + 15) % 30; i, k = divmod(c, 4); l = (32 + 2*e + 2*i - h - k) % 7; m = (a + 11*h + 22*l) // 451
    mo, da = divmod(h + l - 7*m + 114, 31); return datetime.date(y, mo, da + 1)
def daykind(date):
    """'u' weekday, 's' Saturday, 'd' Sunday or holiday"""
    if date.strftime("%m-%d") in FIXED_HOL or (date - easter(date.year)).days in (-47, -2, 60): return "d"
    return "u" if date.weekday() < 5 else "s" if date.weekday() == 5 else "d"

def load_day(path, tmp):
    """-> (date, rows sorted by vehicle, line, time) with local seconds since the epoch"""
    js = os.path.join(tmp, "v.json")
    with lzma.open(path, "rb") as s, open(js, "wb") as o: shutil.copyfileobj(s, o)
    rows = duckdb.sql(f"""select VEIC, COD_LINHA, cast(replace(LAT,',','.') as double), cast(replace(LON,',','.') as double),
        epoch(strptime(DTHR,'%d/%m/%Y %H:%M:%S'))::bigint t from read_json('{js}', format='newline_delimited',
        columns={{VEIC:'VARCHAR',LAT:'VARCHAR',LON:'VARCHAR',DTHR:'VARCHAR',COD_LINHA:'VARCHAR'}}) order by 1, 2, 5""").fetchall()
    os.remove(js)
    days = collections.Counter(datetime.datetime.fromtimestamp(r[4], datetime.timezone.utc).date() for r in rows[::500])
    return days.most_common(1)[0][0], rows

def pattern_path(D, P, SX, SY):
    """the pattern's street path (chains of data.json net) as points with distance along it, and each stop's distance"""
    C = D["net"]["c"]; refs, sidx = P[6], P[7]
    pts = []; starts = []
    for r in refs:
        c = C[abs(r)-1]; x = y = 0; q = []
        for i in range(0, len(c), 2): x += c[i]; y += c[i+1]; q.append((x, y))
        if r < 0: q.reverse()
        starts.append(len(pts) if not pts else len(pts)-1)
        pts += q if not pts else q[1:]
    if len(pts) < 2: return None
    cum = [0.0]
    for (ax, ay), (bx, by) in zip(pts, pts[1:]): cum.append(cum[-1]+math.hypot(bx-ax, by-ay))
    sd = []
    for k in range(len(P[2])):
        if k == len(P[2])-1: sd.append(cum[-1])
        else: sd.append(cum[starts[sidx[k]]] if sidx[k] < len(starts) else cum[-1])
    return pts, cum, sd

def proj(path, x, y, a, b):
    pts, cum = path[0], path[1]; best = None
    for i in range(max(0, a), min(b, len(pts)-1)):
        (ax, ay), (bx, by) = pts[i], pts[i+1]; dx, dy = bx-ax, by-ay; L = dx*dx+dy*dy
        t = max(0.0, min(1.0, ((x-ax)*dx+(y-ay)*dy)/L)) if L else 0.0; d = math.hypot(ax+dx*t-x, ay+dy*t-y)
        if best is None or d < best[2]: best = (i, cum[i]+t*(cum[i+1]-cum[i]), d)
    return best

OFF_S, OFF_M = 600, 900

def trips(path, track, start):
    """one bus's track [(t, x, y)] along a pattern's street path -> list of per-stop passage times (None if unknown)"""
    pts, cum, sd = path; n = len(sd); out = []; cur = None
    def done(c):                                                      # keep a trip that passed most of its stops
        if c and sum(v is not None for v in c[2]) >= 0.8*n: out.append(c[2])
    def begin(t): c = [0, 0.0, [None]*n, t, 1]; c[2][0] = t; return c   # [segment, distance along, passes, last time, next stop]
    for t, x, y in track:
        at0 = math.hypot(x-start[0], y-start[1]) < 100 or math.hypot(x-pts[0][0], y-pts[0][1]) < 100
        if cur is None:
            if at0: cur = begin(t)
            continue
        seg, s0, ps, lt, nk = cur
        if t - lt > 600: done(cur); cur = begin(t) if at0 else None; continue          # GPS gap
        r = proj(path, x, y, bisect.bisect_left(cum, s0-300)-1, bisect.bisect_right(cum, s0+max(900, 15*(t-lt)))+1)   # from a little behind to 900 m ahead (more after a gap: up to 54 km/h)
        if r is None or r[2] > 80:
            # off the drawn path: often a detour where the drawn streets differ from the road the bus takes. Keep the trip
            # while the bus stays within a few hundred metres and comes back further along (stops in between interpolated)
            if t - lt > OFF_S or (r is not None and r[2] > OFF_M): done(cur); cur = None
            continue
        i, s, _ = r
        if s < s0 - 250:
            # backwards: back at the start = a new trip; far back = not this pattern; a little = a loop inside a terminal
            # on the way, or GPS jitter: ignore
            if at0 or s < s0 - 1500: done(cur); cur = begin(t) if at0 else None
            continue
        if s > s0:
            while nk < n and sd[nk] - (80 if nk == n-1 else 0) <= s:   # the last stop: buses park short of the path's end
                ps[nk] = lt + (t-lt)*max(0.0, min(1.0, (sd[nk]-s0)/(s-s0))); nk += 1
            cur[0], cur[1], cur[4] = i, s, nk
        cur[3] = t
        if s < 60 and at0: ps[0] = t                                  # still at the first stop: leaves later
        if nk >= n: done(cur); cur = None
    done(cur)
    return out

def trips_straight(pts, track):
    """the same along straight lines between stops (some lines match better this way: kept per day, whichever finds more)"""
    n = len(pts); out = []; cur = None; x0, y0 = pts[0]
    def done(c):
        if c and sum(v is not None for v in c[1]) >= 0.8*n: out.append(c[1])
    for t, x, y in track:
        at0 = math.hypot(x-x0, y-y0) < 100
        if cur is None:
            if at0: cur = [0.0, [None]*n, t]; cur[1][0] = t
            continue
        f0, ps, lt = cur
        if t - lt > 600: done(cur); cur = None; continue
        best = None
        for i in range(max(0, int(f0)-1), min(int(f0)+4, n-1)):
            (ax, ay), (bx, by) = pts[i], pts[i+1]; dx, dy = bx-ax, by-ay; L = dx*dx+dy*dy
            u = max(0.0, min(1.0, ((x-ax)*dx+(y-ay)*dy)/L)) if L else 0.0; d = math.hypot(ax+dx*u-x, ay+dy*u-y)
            if best is None or d < best[1]: best = (i+u, d)
        if best is None or best[1] > 100:
            if t - lt > 240: done(cur); cur = None
            continue
        f = best[0]
        if f < f0 - 0.3:
            done(cur); cur = None
            if at0: cur = [0.0, [None]*n, t]; cur[1][0] = t
            continue
        if f > f0:
            for k in range(int(f0)+1, int(f)+1):
                if ps[k] is None: ps[k] = lt + (t-lt)*(k-f0)/(f-f0)
            cur[0] = f
        cur[2] = t
        if f < 0.3 and at0: ps[0] = t
        if cur[0] >= n-1.05: done(cur); cur = None
    done(cur)
    return out

def day_passes(D, rows):
    st = D["stops"]; SX = [(v/1e5-LON0)*KX for v in st["lo"]]; SY = [(v/1e5-LAT0)*KY for v in st["la"]]
    bycode = collections.defaultdict(list); PATH = {}
    for pi, P in enumerate(D["pats"]):
        if D["routes"][P[0]][3] == "AMEP" or len(P[2]) < 2 or not P[6]: continue
        p = pattern_path(D, P, SX, SY)
        if p: PATH[pi] = p; bycode[D["routes"][P[0]][0]].append(pi)
    resP = collections.defaultdict(list); resS = collections.defaultdict(list); i = 0; N = len(rows)
    while i < N:
        v, l = rows[i][0], rows[i][1]; j = i; track = []; last = -99
        while j < N and rows[j][0] == v and rows[j][1] == l:
            r = rows[j]
            if r[4] - last >= 10: track.append((r[4], (r[3]-LON0)*KX, (r[2]-LAT0)*KY)); last = r[4]   # positions come every ~5 s: 10 s is plenty
            j += 1
        for pi in bycode.get(l, ()):
            S0 = D['pats'][pi][2]; resP[pi] += trips(PATH[pi], track, (SX[S0[0]], SY[S0[0]])); resS[pi] += trips_straight([(SX[s], SY[s]) for s in S0], track)
        i = j
    return {pi: (resP[pi] if len(resP[pi]) >= len(resS[pi]) else resS[pi]) for pi in set(resP) | set(resS) if resP[pi] or resS[pi]}

def build(D, days):
    """days: [(date, passes)] -> hist dict"""
    segs = collections.defaultdict(lambda: collections.defaultdict(list))   # pi -> k -> [sec] (weekdays)
    segall = collections.defaultdict(lambda: collections.defaultdict(list))
    for date, res in days:
        wk = daykind(date) == "u"
        for pi, L in res.items():
            for ps in L:
                for k in range(len(ps)-1):
                    if ps[k] is not None and ps[k+1] is not None:
                        dt = ps[k+1]-ps[k]
                        if 0 < dt < 1800: (segs if wk else segall)[pi][k].append(dt); segall[pi][k].append(dt) if wk else None
    out = {}
    for pi in set(segs) | set(segall):
        L = len(D["pats"][int(pi)][2])
        base = []
        for k in range(L-1):
            a = segs[pi].get(k) or segall[pi].get(k)
            base.append(round(statistics.median(a)) if a and len(a) >= 3 else None)
        if sum(b is None for b in base) > 0.2*(L-1): continue
        # fill gaps with neighbours' average
        known = [b for b in base if b]; avg = sum(known)/len(known) if known else 60
        base = [b if b else round(avg) for b in base]; base = [max(1, b) for b in base]
        H = {"b": base}
        for dtk in "usd":
            byh = collections.defaultdict(lambda: collections.defaultdict(list))   # hour -> chunk -> [ratio]
            for date, res in days:
                k_ = daykind(date)
                if k_ != dtk: continue
                for ps in res.get(pi, ()):
                    for c in range(0, L-1, CH):
                        ks = [k for k in range(c, min(c+CH, L-1)) if ps[k] is not None and ps[k+1] is not None]
                        if len(ks) < max(1, min(CH, L-1-c)//2): continue
                        tt = sum(ps[k+1]-ps[k] for k in ks); bb = sum(base[k] for k in ks)
                        if tt <= 0 or bb <= 0: continue
                        h = int((ps[ks[0]] % 86400) // 3600); byh[h][c//CH].append(tt/bb)
            rows = []
            for h in sorted(byh):
                fs = []
                for c in range((L-2)//CH+1):
                    a = byh[h].get(c, [])
                    fs.append(round(100*statistics.median(a)) if len(a) >= MINTRIPS else 0)   # 0: unknown -> 100
                if any(fs): rows.append([h] + fs)
            if rows: H[dtk] = rows
        out[str(pi)] = H
    return out

if __name__ == "__main__":
    D = json.load(open(sys.argv[1], encoding="utf-8")); outf = sys.argv[2]; files = sys.argv[3:]
    tmp = tempfile.mkdtemp(); days = []
    for f in files:
        date, rows = load_day(f, tmp); res = day_passes(D, rows)
        print(f"{os.path.basename(f)}: {date} {date.strftime('%a')} {len(rows)} positions, {sum(len(v) for v in res.values())} trips on {len(res)} patterns", flush=True)
        days.append((date, res))
    H = build(D, days)
    out = {"gen": str(max(d for d, _ in days)), "ch": CH}
    for pi, h in H.items():                                   # keyed by what stays the same across weekly rebuilds of data.json
        P = D["pats"][int(pi)]; k = f'{D["routes"][P[0]][0]}|{P[1]}|{D["stops"]["n"][P[2][0]]}|{len(P[2])}'
        out.setdefault(k, h)
    json.dump(out, open(outf, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print("patterns", len(H), "size", os.path.getsize(outf))
