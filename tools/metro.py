"""Add the AMEP metropolitan lines (from metro_fetch.py) to data.json.

Lines that URBS already publishes (same code) are skipped. Stops on the same pole as an URBS stop
(within 10 m) are shared, so transfers work; terminal and tube-station platforms take the URBS name
of the station they belong to, so changing there counts as inside the terminal.

Each route row gets two extra fields: [6] the fare in centavos [cash, card], [7] 1 if the line is
part of the integrated network (free transfer inside terminals), 0 if not.

Usage: python3 -I metro.py <metro_raw.json> <amep_lines.json> <data.json>
"""
import json, math, re, sys, collections

rawf, tablef, dataf = sys.argv[1], sys.argv[2], sys.argv[3]
M = json.load(open(rawf, encoding="utf-8"))
TABLE = json.load(open(tablef, encoding="utf-8"))
d = json.load(open(dataf, encoding="utf-8"))
routes, stops, pats, shapes = d["routes"], d["stops"], d["pats"], d["shapes"]

LAT0, LON0 = -25.4296, -49.2713
KX, KY = 111320 * math.cos(math.radians(LAT0)), 110540
xy = lambda la, lo: ((lo - LON0) * KX, (la - LAT0) * KY)

# AMEP category -> (app category, colour, ink, integrated)
METRO_COL = "#8e4fb0"
def category(cat):
    c = re.sub(r"\s*\(.*$", "", cat or "").strip().lower()
    if c.startswith("linha direta"): return "LINHA DIRETA", "#8a9298", "#fff", 1
    if c == "troncal": return "TRONCAL", "#e0ad00", "#1b1f1d", 1
    if c == "alimentador": return "ALIMENTADOR", "#ef7d1a", "#fff", 1
    if c == "expresso": return "EXPRESSO", "#d0312d", "#fff", 1
    if c == "madrugueiro": return "MADRUGUEIRO", "#3b3f8f", "#fff", 1
    if c in ("integração", "intercidades integrado"): return "METROPOLITANA", METRO_COL, "#fff", 1
    return "METROPOLITANA", METRO_COL, "#fff", 0          # convencional, intercidades, linha local: own fare

SMALL = {"de", "da", "do", "das", "dos", "e", "a", "o", "via"}
ROMAN = re.compile(r"^\(?(i{1,3}|iv|v|vi{1,3}|ix|x)\)?[.,]?$")
def title(s):
    if sum(ch.isupper() for ch in s) < 0.6 * sum(ch.isalpha() for ch in s): return s
    w = s.lower().split(" ")
    return " ".join(x.upper() if ROMAN.match(x) or re.match(r"^[a-z]\d+$", x) else (x if (x in SMALL and i) else x[:1].upper() + x[1:]) for i, x in enumerate(w))

def clean(n):
    n = re.sub(r"\s+", " ", n).strip()
    n = re.sub(r"^\(SEDE\)\s*", "", n, flags=re.I)
    if re.match(r"^(terminal|esta[cç][aã]o|pra[cç]a)\b", n, re.I):
        n = re.sub(r"\s*\(.*$", "", n)                       # platform / direction notes
        n = re.sub(r"\s+-\s+sentido.*$", "", n, flags=re.I)
        n = re.sub(r"\s+sentido\s.*$", "", n, flags=re.I)
        n = re.sub(r"\s+-\s+.*$", "", n)                    # "Terminal Guaraituba - TV", "- Metropolitano": same station
    n = n.replace("ESTAÇÃO Tubo", "Estação Tubo")
    return title(n).strip(" -,")

def decode(s):            # Google encoded polyline (precision 5)
    pts, i, la, lo = [], 0, 0, 0
    while i < len(s):
        for k in (0, 1):
            sh = r = 0
            while True:
                b = ord(s[i]) - 63; i += 1; r |= (b & 31) << sh; sh += 5
                if b < 32: break
            v = ~(r >> 1) if r & 1 else r >> 1
            if k == 0: la += v
            else: lo += v
        pts.append((la / 1e5, lo / 1e5))
    return pts

def dp(pts, tol):
    if len(pts) < 3: return pts
    keep = [0] * len(pts); keep[0] = keep[-1] = 1; st = [(0, len(pts) - 1)]
    while st:
        i, j = st.pop(); (x1, y1), (x2, y2) = pts[i], pts[j]; dx, dy = x2 - x1, y2 - y1; L = math.hypot(dx, dy) or 1e-9
        bi, bd = -1, tol
        for k in range(i + 1, j):
            x, y = pts[k]; dd = abs(dy * x - dx * y + x2 * y1 - y2 * x1) / L
            if dd > bd: bi, bd = k, dd
        if bi >= 0: keep[bi] = 1; st += [(i, bi), (bi, j)]
    return [p for p, k in zip(pts, keep) if k]

# ---- existing stops, for sharing poles and station names
NS0 = len(stops["n"])
SX = [(stops["lo"][i] / 1e5 - LON0) * KX for i in range(NS0)]
SY = [(stops["la"][i] / 1e5 - LAT0) * KY for i in range(NS0)]
G = 100; grid = collections.defaultdict(list)
for i in range(NS0): grid[(int(SX[i] // G), int(SY[i] // G))].append(i)
def near(x, y, r):
    out = []
    for gx in range(int((x - r) // G), int((x + r) // G) + 1):
        for gy in range(int((y - r) // G), int((y + r) // G) + 1):
            for i in grid.get((gx, gy), ()):
                dd = math.hypot(SX[i] - x, SY[i] - y)
                if dd <= r: out.append((dd, i))
    return sorted(out)

sid = {}
stats = collections.Counter()
def stop_index(s):
    k = s["stopId"]
    if k in sid: return sid[k]
    x, y = xy(s["lat"], s["lon"])
    nm = clean(s["stopName"])
    hit = near(x, y, 10)
    if hit:
        sid[k] = hit[0][1]; stats["shared_pole"] += 1; return sid[k]
    kind = re.match(r"^(terminal|esta[cç][aã]o)", nm, re.I)
    if kind:
        w = kind.group(1)[:5].lower()
        for dd, i in near(x, y, 160):
            if stops["n"][i].lower().startswith(w) and i < NS0:
                nm = stops["n"][i]; stats["station_name"] += 1; break
    sid[k] = len(stops["n"])
    stops["n"].append(nm); stops["la"].append(round(s["lat"] * 1e5)); stops["lo"].append(round(s["lon"] * 1e5))
    return sid[k]

urbs_codes = {r[0] for r in routes}
for L in M["lines"]:
    code, _, name = L["name"].partition(" - ")
    code = code.strip()
    if code in urbs_codes: stats["skipped_urbs"] += 1; continue
    t = TABLE.get(code)
    cash, card, cat = (t if t else [600, 590, ""])
    cash = 600 if cash is None else cash; card = cash if card is None else card
    app_cat, col, ink, integ = category(cat)
    if code.startswith(("A", "B")) and "linha direta" in name.lower(): app_cat, col, ink, integ = category("Linha Direta")
    acc = all(x.get("w") for tt in L["tt"].values() if isinstance(tt, dict) for dep in tt.values() for x in dep)
    ri = len(routes)
    routes.append([code, title(name.strip()), col, app_cat, ink, "", [cash, card], integ])
    # departures per variant and day
    deps = collections.defaultdict(lambda: collections.defaultdict(set))
    for day, tt in L["tt"].items():
        if not isinstance(tt, dict): continue
        for lst in tt.values():
            for x in lst: deps[x["id"]][day].add(x["seconds"])
    for v in L["info"]:
        if not deps.get(v["tripId"]): stats["variant_unused"] += 1; continue
        seq, offs, dist, px = [], [], [], None
        for s in v["stops"]:
            i = stop_index(s)
            if seq and seq[-1] == i: continue
            x, y = xy(s["lat"], s["lon"])
            dd = s["dist"] * 1000 if s.get("dist") is not None else (dist[-1] + 1.25 * math.hypot(x - px[0], y - px[1]) if dist else 0)
            seq.append(i); offs.append(s.get("time")); dist.append(dd); px = (x, y)
        if len(seq) < 2: continue
        if offs[0] is None: offs[0] = 0
        if offs[-1] is None:                                  # no time at the end: 18 km/h from the last known
            k = max(j for j, o in enumerate(offs) if o is not None); offs[-1] = offs[k] + (dist[-1] - dist[k]) / 5; stats["end_time_guessed"] += 1
        for k in range(len(offs)):                            # missing times: interpolate by distance
            if offs[k] is None:
                p = max(j for j in range(k) if offs[j] is not None); q = min(j for j in range(k + 1, len(offs)) if offs[j] is not None)
                f = (dist[k] - dist[p]) / (dist[q] - dist[p]) if dist[q] > dist[p] else 0
                offs[k] = offs[p] + f * (offs[q] - offs[p]); stats["time_interpolated"] += 1
        cum = [round(x - dist[0]) for x in dist]
        for k in range(1, len(cum)):                       # distances must not go backwards
            if cum[k] < cum[k - 1]: cum[k] = cum[k - 1]
        off = [o - offs[0] for o in offs]
        for k in range(1, len(off)):
            if off[k] < off[k - 1]: off[k] = off[k - 1]
        # anchors: the fewest stops from which the app's distance interpolation stays within 40 s of AMEP's times
        anc = {0, len(seq) - 1}
        while True:
            a = sorted(anc); worst = (40, None)
            for p, q in zip(a, a[1:]):
                for k in range(p + 1, q):
                    f = (cum[k] - cum[p]) / (cum[q] - cum[p]) if cum[q] > cum[p] else 0
                    e = abs(off[p] + f * (off[q] - off[p]) - off[k])
                    if e > worst[0]: worst = (e, k)
            if worst[1] is None: break
            anc.add(worst[1])
        anc = sorted(anc)
        tt = {}
        for day, starts in deps[v["tripId"]].items():
            tt[day] = [round(st + off[k]) for st in sorted(starts) for k in anc]
        head = title(re.sub(r"\s+", " ", v["tripName"]).strip())
        pats.append([ri, head, seq, cum, anc, tt])
        stats["patterns"] += 1; stats["trips"] += sum(len(x) for x in deps[v["tripId"]].values())
        # shape
        pts = dp([xy(la, lo) for la, lo in decode(v["shape"] or "")], 3)
        if len(pts) >= 2:
            enc, px, py = [], 0, 0
            for x, y in pts:
                X, Y = round(x), round(y); enc += [X - px, Y - py]; px, py = X, Y
            shapes.append([ri, enc])
    stats["lines"] += 1

# URBS lines: integrated, URBS fare
for r in routes:
    if len(r) == 6: r += [0, 1]
d["metro"] = M.get("days")
json.dump(d, open(dataf, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
print(dict(stats), "stops now", len(stops["n"]))
