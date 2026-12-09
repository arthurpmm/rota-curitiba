"""Add footpaths (layer 10) and pedestrian squares (layer 11) to basemap.json from a footpath export."""
import json, math, sys
src, bm = sys.argv[1], sys.argv[2]
LAT0, LON0 = -25.4296, -49.2713
KX, KY = 111320*math.cos(math.radians(LAT0)), 110540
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
def enc(pts):
    out = []; px = py = 0
    for x, y in pts: X, Y = round(x), round(y); out += [X-px, Y-py]; px, py = X, Y
    return out
b = json.load(open(bm, encoding="utf-8")); paths = []; areas = []
for e in json.load(open(src, encoding="utf-8"))["elements"]:
    t = e.get("tags", {}); g = [p for p in e.get("geometry", []) if p]
    if len(g) < 2: continue
    pts = [((p["lon"]-LON0)*KX, (p["lat"]-LAT0)*KY) for p in g]
    closed = e.get("nodes") and e["nodes"][0] == e["nodes"][-1]
    if closed and (t.get("area") == "yes" or t.get("place") == "square"): areas.append(enc(dp(pts, 2)))
    elif t.get("highway"): paths.append(enc(dp(pts)))
b["layers"]["10"] = paths; b["layers"]["11"] = areas
json.dump(b, open(bm, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
print("footpaths", len(paths), "squares", len(areas))
