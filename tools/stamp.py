"""Write each data file's content fingerprint into index.html (const FILEV), so phones download a file again only when it
actually changed, instead of everything on every app update. Run after changing any of these files (update.py does)."""
import hashlib, os, re, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = ["data", "hist", "places", "walk", "basemap", "basemap_rmc"]
def stamp():
    v = {}
    for f in FILES:
        p = os.path.join(ROOT, f + ".json")
        if os.path.exists(p): v[f] = hashlib.sha1(open(p, "rb").read()).hexdigest()[:10]
    line = "const FILEV=" + "{" + ",".join(f"{k}:'{h}'" for k, h in v.items()) + "};   // data files' fingerprints (tools/stamp.py)"
    ip = os.path.join(ROOT, "index.html"); s = open(ip, encoding="utf-8").read()
    s2, n = re.subn(r"const FILEV=\{[^}]*\};[^\n]*", lambda m: line, s)
    if n != 1: sys.exit("FILEV line not found in index.html")
    if s2 != s: open(ip, "w", encoding="utf-8").write(s2)
    return v
if __name__ == "__main__": print(stamp())
