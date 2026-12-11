"""Weekly URBS + AMEP (metropolitan) timetable refresh for Rota Curitiba.

Downloads the newest URBS open-data snapshot from dadosabertos.c3sl.ufpr.br,
rebuilds data.json with the same steps used to build the app, and bumps the app
version only when buses, stops or times actually changed.

Usage (from the repository root):  python3 tools/update.py
Exit code 0 always; prints CHANGED=1 or CHANGED=0 for the workflow.
"""
import datetime, json, lzma, os, re, shutil, subprocess, sys, tempfile, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
BASE = "https://dadosabertos.c3sl.ufpr.br/curitibaurbs/"
FILES = ["linhas", "pontosLinha", "shapeLinha", "tabelaLinha", "pois"]


def fetch(url, dest):
    req = urllib.request.Request(url, headers={"User-Agent": "rota-curitiba-updater"})
    with urllib.request.urlopen(req, timeout=300) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f)


def newest_date():
    today = datetime.datetime.now(datetime.timezone.utc).date()
    for back in range(0, 10):
        d = today - datetime.timedelta(days=back)
        pref = d.strftime("%Y_%m_%d")
        try:
            req = urllib.request.Request(BASE + f"{pref}_tabelaLinha.json.xz", method="HEAD")
            with urllib.request.urlopen(req, timeout=60) as r:
                if r.status == 200:
                    return pref
        except Exception:
            continue
    return None


def content(d):
    """Everything that matters for routing, without the snapshot date."""
    return json.dumps({k: d.get(k) for k in ("routes", "stops", "pats")}, sort_keys=True)   # timetables, stops, lines


def main():
    pref = newest_date()
    if not pref:
        print("No URBS snapshot found in the last 10 days"); print("CHANGED=0"); return
    current = json.load(open(os.path.join(ROOT, "data.json"), encoding="utf-8"))
    cur_gen = current.get("gen", "")
    print("newest URBS snapshot:", pref, "| app has:", cur_gen)

    tmp = tempfile.mkdtemp()
    raw = os.path.join(tmp, "raw"); os.makedirs(raw)
    for f in FILES:
        xz = os.path.join(raw, f"{pref}_{f}.json.xz")
        fetch(BASE + f"{pref}_{f}.json.xz", xz)
        with lzma.open(xz, "rb") as s, open(xz[:-3], "wb") as o:
            shutil.copyfileobj(s, o)
    with lzma.open(os.path.join(TOOLS, "data", "osm_addresses.txt.xz"), "rb") as s, open(os.path.join(tmp, "addr.txt"), "wb") as o:
        shutil.copyfileobj(s, o)
    with lzma.open(os.path.join(TOOLS, "data", "roads.json.xz"), "rb") as s, open(os.path.join(tmp, "roads.json"), "wb") as o:
        shutil.copyfileobj(s, o)

    out = os.path.join(tmp, "data.json")
    run = lambda *a: subprocess.run([sys.executable, "-I", *a], check=True)
    run(os.path.join(TOOLS, "build.py"), raw, pref, out)
    metro = os.path.join(tmp, "metro_raw.json")          # AMEP metropolitan lines (editor.mobilibus.com, project 190vp)
    try:
        run(os.path.join(TOOLS, "metro_fetch.py"), metro)
    except Exception as e:
        print("AMEP download failed, using the last good download:", e)
        with lzma.open(os.path.join(TOOLS, "data", "metro_raw.json.xz"), "rb") as s, open(metro, "wb") as o:
            shutil.copyfileobj(s, o)
    else:
        with open(metro, "rb") as s, lzma.open(os.path.join(TOOLS, "data", "metro_raw.json.xz"), "wb", preset=9) as o:
            shutil.copyfileobj(s, o)
    run(os.path.join(TOOLS, "metro.py"), metro, os.path.join(TOOLS, "data", "amep_lines.json"), out)
    run(os.path.join(TOOLS, "addr.py"), raw, pref, out, os.path.join(tmp, "addr.txt"))
    with lzma.open(os.path.join(TOOLS, "data", "rmc_addresses.txt.xz"), "rb") as s, open(os.path.join(tmp, "rmc_addr.txt"), "wb") as o:
        shutil.copyfileobj(s, o)
    run(os.path.join(TOOLS, "rmc_addr.py"), os.path.join(tmp, "rmc_addr.txt"), out)      # streets of the metropolitan cities
    d = json.load(open(out, encoding="utf-8"))
    d["addr"]["pois"] = []
    try:                                   # which direction is IDA / VOLTA in the live feed (tools/sentido.py)
        sent = json.load(open(os.path.join(TOOLS, "data", "sentido.json"), encoding="utf-8"))
        keys = {d["routes"][P[0]][0] + "|" + P[1] + "|" + d["stops"]["n"][P[2][0]] for P in d["pats"]}
        d["sent"] = {k: v for k, v in sent.items() if k in keys}
    except FileNotFoundError:
        pass                                   # places live in places.json
    for r in d["routes"]:
        r[1] = re.sub(r"/v\. ", "/V. ", r[1])
    json.dump(d, open(out, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    run(os.path.join(TOOLS, "snapshapes.py"), os.path.join(tmp, "roads.json"), out)

    # GPS logs of the last days: the last 10 weekdays, and 6 Saturdays and 6 Sundays/holidays (fewer buses: more days for
    # steady times); a file named YYYY_MM_DD holds the GPS of the day before. Newest first.
    sys.path.insert(0, TOOLS); import hist as H
    logs = []; want = {"u": 10, "s": 6, "d": 6}; day = datetime.datetime.strptime(pref, "%Y_%m_%d").date()
    if os.environ.get("SKIP_HIST"): want = {"u": 3, "s": 0, "d": 0}
    for back in range(0, 50):
        f = day - datetime.timedelta(days=back); k = H.daykind(f - datetime.timedelta(days=1))
        if want[k] <= 0: continue
        dd = f.strftime("%Y_%m_%d"); p = os.path.join(raw, f"{dd}_veiculos.json.xz")
        try: fetch(BASE + f"{dd}_veiculos.json.xz", p); logs.append(p); want[k] -= 1
        except Exception: pass
        if not any(want.values()): break
    # where the buses drove on the 3 newest weekdays (weekend service skips some variants): lines are drawn along those
    # streets, detours included, and stops they no longer pass are marked (tools/gpsroads.py, netpaths.py). Without it,
    # the URBS shapes alone guide the paths.
    gps = []
    try:
        wk = [p for p in logs if H.daykind(datetime.datetime.strptime(os.path.basename(p)[:10], "%Y_%m_%d").date()
                                           - datetime.timedelta(days=1)) == "u"][:3]
        if len(wk) >= 2:
            gpsf = os.path.join(tmp, "gps.json"); run(os.path.join(TOOLS, "gpsroads.py"), gpsf, *wk); gps = [gpsf]
    except Exception as e:
        print("GPS roads not used:", e)
    run(os.path.join(TOOLS, "netpaths.py"), os.path.join(tmp, "roads.json"), out, *gps)      # street paths + shared chains
    new = json.load(open(out, encoding="utf-8"))

    # typical travel times between stops, from those GPS logs (tools/hist.py); a failure keeps the old file
    histf = os.path.join(ROOT, "hist.json"); hist_new = False
    try:
        if os.environ.get("SKIP_HIST"): raise RuntimeError("skipped (SKIP_HIST)")
        if len(logs) >= 5:
            hout = os.path.join(tmp, "hist.json"); run(os.path.join(TOOLS, "hist.py"), out, hout, *logs)
            old_h = open(histf, encoding="utf-8").read() if os.path.exists(histf) else ""
            if open(hout, encoding="utf-8").read() != old_h: shutil.copy(hout, histf); hist_new = True
    except Exception as e:
        print("travel times not rebuilt:", e)
    for p in logs: os.remove(p)

    if content(new) == content(current) and not hist_new:
        print("Timetables unchanged since", cur_gen); print("CHANGED=0"); return

    shutil.copy(out, os.path.join(ROOT, "data.json"))
    # bump the app version so phones reload, and the snapshot date in the README
    idx = os.path.join(ROOT, "index.html"); h = open(idx, encoding="utf-8").read()
    ver = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d") + ".u"
    h = re.sub(r'const APP_VERSION="[^"]+";', f'const APP_VERSION="{ver}";', h)
    open(idx, "w", encoding="utf-8").write(h)
    sys.path.insert(0, TOOLS); import stamp; stamp.stamp()     # fingerprints of the data files that changed
    rd = os.path.join(ROOT, "README.md")
    if os.path.exists(rd):
        t = open(rd, encoding="utf-8").read()
        t = re.sub(r"\(snapshot [0-9/]+\)", f"(snapshot {new['gen']})", t)
        open(rd, "w", encoding="utf-8").write(t)
    print("Updated to URBS data", new["gen"]); print("CHANGED=1")


if __name__ == "__main__":
    main()
