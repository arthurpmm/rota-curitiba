"""Add street addresses of the metropolitan cities (OpenStreetMap) to data.json's address index.

Streets are keyed by city + street name, so "Rua XV de Novembro" in Colombo stays apart from the one in
Curitiba; the city is shown where Curitiba streets show the neighbourhood.

Input: rmc_addresses.txt (city|name|addr:street|addr:housenumber|lat|lon; a row without a house number is
a named street piece, used to place streets that have no numbers).
Usage: python3 -I rmc_addr.py <rmc_addresses.txt> <data.json>
"""
import json, math, re, sys, unicodedata, collections

src, datafile = sys.argv[1], sys.argv[2]
LAT0, LON0 = -25.4296, -49.2713
KX, KY = 111320 * math.cos(math.radians(LAT0)), 110540
xy = lambda la, lo: (round((lo - LON0) * KX), round((la - LAT0) * KY))
def strip(s): return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn").lower()
TYPES = {"r": "rua", "rua": "rua", "av": "avenida", "avenida": "avenida", "al": "alameda", "alameda": "alameda", "tv": "travessa", "trav": "travessa", "travessa": "travessa",
         "pca": "praca", "pc": "praca", "praca": "praca", "rod": "rodovia", "rodovia": "rodovia", "estr": "estrada", "estrada": "estrada", "lgo": "largo", "largo": "largo"}
TITLES = {"prof": "professor", "profa": "professora", "dr": "doutor", "dra": "doutora", "cel": "coronel", "gen": "general", "dep": "deputado", "sen": "senador", "eng": "engenheiro",
          "des": "desembargador", "pe": "padre", "sta": "santa", "sto": "santo", "mal": "marechal", "cap": "capitao", "ten": "tenente", "maj": "major", "pres": "presidente",
          "gov": "governador", "com": "comendador", "brig": "brigadeiro", "alm": "almirante", "min": "ministro", "cons": "conselheiro", "ver": "vereador", "vig": "vigario",
          "d": "dom", "nsa": "nossa", "sra": "senhora", "n": "nossa", "s": "sao"}
STOP = {"de", "da", "do", "das", "dos", "e"}
def key(street):
    w = re.findall(r"[a-z0-9]+", strip(street))
    if not w: return None
    t = TYPES.get(w[0]); rest = w[1:] if t else w
    return (t or "rua") + " " + " ".join(TITLES.get(x, x) for x in rest if x not in STOP)
def nice(names):
    def score(n): return (n.split(" ")[0] in ("Rua", "Avenida", "Alameda", "Travessa", "Praça", "Rodovia", "Estrada"), -n.count("."), names[n])
    n = max(names, key=score)
    return re.sub(r"^R\.\s*", "Rua ", re.sub(r"^Av\.\s*", "Avenida ", n))

d = json.load(open(datafile, encoding="utf-8"))
O = collections.defaultdict(lambda: {"names": collections.Counter(), "num": collections.defaultdict(list), "geo": []})
for ln in open(src, encoding="utf-8"):
    p = ln.rstrip("\n").split("|")
    if len(p) != 6: continue
    city, name, street, hn = p[0], p[1].strip(), p[2].strip(), p[3].strip()
    try: x, y = xy(float(p[4]), float(p[5]))
    except ValueError: continue
    if hn and street:
        m = re.match(r"\d{1,5}", hn); k = key(street)
        if not m or not k: continue
        n = int(m.group()); S = O[(city, k)]; S["names"][street] += 1; S["num"][n // 10 * 10].append((n, x, y))
    elif name:
        k = key(name)
        if k and re.match(r"^(rua|avenida|alameda|travessa|praca|rodovia|estrada|largo)\b", k):
            S = O[(city, k)]; S["names"][name] += 3; S["geo"].append((x, y))
out, withnum = [], 0
for (city, k), S in O.items():
    pts = []
    for b, L in sorted(S["num"].items()):
        pts.append((round(sum(a for a, _, _ in L) / len(L)), round(sum(x for _, x, _ in L) / len(L)), round(sum(y for _, _, y in L) / len(L))))
    if pts: withnum += 1
    elif S["geo"]:
        g = S["geo"]; step = max(1, len(g) // 8); pts = [(-1, x, y) for x, y in g[::step]]
    if not pts: continue
    out.append([nice(S["names"]), city, [v for q in pts for v in q]])
d["addr"]["streets"] += out
json.dump(d, open(datafile, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
print("metropolitan streets", len(out), "with house numbers", withnum)
