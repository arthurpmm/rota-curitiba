"""Download AMEP metropolitan bus data (official viewer at editor.mobilibus.com, project 190vp).

For every line: route shapes, stops with time offsets, and the timetable of one
weekday, one Saturday and one Sunday. Writes one JSON file.

Usage: python3 -I metro_fetch.py <out.json>
"""
import concurrent.futures, datetime, json, re, sys, time, urllib.request

B = "https://editor.mobilibus.com"
P = "190vp"
UA = {"User-Agent": "rota-curitiba-updater (github.com/arthurpmm/rota-curitiba)"}
HOL = {"01-01", "04-21", "05-01", "09-07", "09-08", "10-12", "11-02", "11-15", "11-20", "12-25"}   # national + Curitiba


def req(path, body=None, tries=4):
    for k in range(tries):
        try:
            data = None if body is None else (body if isinstance(body, str) else json.dumps(body)).encode()
            r = urllib.request.Request(B + path, data=data, headers={**UA, "Content-Type": "application/json;charset=UTF-8"})
            with urllib.request.urlopen(r, timeout=60) as f:
                return json.loads(f.read().decode("utf-8"))
        except Exception as e:
            if k == tries - 1: raise
            time.sleep(2 + 3 * k)


def days():
    """Next ordinary weekday, Saturday and Sunday (skipping holidays and the Christmas/New Year weeks)."""
    out, d = {}, datetime.date.today() + datetime.timedelta(days=1)
    while len(out) < 3:
        md = d.strftime("%m-%d")
        quiet = md in HOL or md >= "12-22" or md <= "01-04"
        k = "d" if d.weekday() == 6 else "s" if d.weekday() == 5 else "u"
        if not quiet and k not in out: out[k] = d.isoformat()
        d += datetime.timedelta(days=1)
    return out


def main(out):
    r = urllib.request.Request(f"{B}/web/bus2you/{P}", headers=UA)
    html = urllib.request.urlopen(r, timeout=60).read().decode("utf-8")
    lines = re.findall(r'<option value="([0-9a-z]+)">([^<]+)<', html)
    D = days()
    print(len(lines), "lines; days", D)

    def one(item):
        rid, name = item
        info = req("/web/get-route-info", rid)
        time.sleep(0.2)
        tt = {}
        for k, day in D.items():
            tt[k] = req("/web/get-timetable-by-day", {"route": rid, "day": day, "project": P})
            time.sleep(0.2)
        return dict(id=rid, name=name.strip(), info=info, tt=tt)

    res = []
    with concurrent.futures.ThreadPoolExecutor(4) as ex:
        for i, x in enumerate(ex.map(one, lines)):
            res.append(x)
            if i % 25 == 0: print(i, x["name"], flush=True)
    json.dump(dict(days=D, lines=res), open(out, "w", encoding="utf-8"), ensure_ascii=False)
    print("ok", len(res))


if __name__ == "__main__":
    main(sys.argv[1])
