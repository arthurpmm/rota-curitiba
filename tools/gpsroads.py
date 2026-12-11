"""Where each line's buses actually drove in the last days, and in which direction, from the URBS GPS logs.

Output: {line code: [cx, cy, heading, passes, ...]} with 20 m cells (metres from the app's origin, divided by 20), the
direction of travel in 8 sectors of 45° (0 = east, counter-clockwise; 8 = unknown, e.g. a bus standing still) and the
number of separate passes (a bus in a cell counts once per 2 minutes and direction). netpaths.py uses it to draw lines
along the streets the buses use, in the direction they use them (detours for road works included), and to mark stops
the buses no longer pass.

Usage: python3 -I gpsroads.py <out.json> <YYYY_MM_DD_veiculos.json.xz> ...
"""
import json, lzma, math, os, shutil, sys, tempfile
import duckdb

LAT0, LON0 = -25.4296, -49.2713
KX, KY = 111320 * math.cos(math.radians(LAT0)), 110540     # as in netpaths.py
CELL = 20

def main():
    out, logs = sys.argv[1], sys.argv[2:]
    tmp = tempfile.mkdtemp(); parts = []
    try:
        for p in logs:
            j = os.path.join(tmp, os.path.basename(p)[:-3])
            with lzma.open(p, "rb") as s, open(j, "wb") as o: shutil.copyfileobj(s, o)
            parts.append(j)
        files = "[" + ",".join("'" + p + "'" for p in parts) + "]"
        c = duckdb.connect()
        rows = c.execute(f"""
          with p as (
            select COD_LINHA l, VEIC v,
                   (cast(replace(LON, ',', '.') as double) - ({LON0})) * {KX} x,
                   (cast(replace(LAT, ',', '.') as double) - ({LAT0})) * {KY} y,
                   epoch(strptime(DTHR, '%d/%m/%Y %H:%M:%S'))::bigint t
            from read_json({files}, format='newline_delimited',
                           columns={{COD_LINHA:'VARCHAR', VEIC:'VARCHAR', LAT:'VARCHAR', LON:'VARCHAR', DTHR:'VARCHAR'}})
            where LAT is not null and LON is not null and COD_LINHA is not null and DTHR is not null),
          q as (select *, lag(x) over w px, lag(y) over w py, lag(t) over w pt from p
                window w as (partition by v, l order by t)),
          g as (select l, v, round(x / {CELL})::int cx, round(y / {CELL})::int cy, t // 120 w,
                  case when px is not null and t - pt <= 60 and sqrt((x - px) * (x - px) + (y - py) * (y - py)) between 6 and 400
                       then (floor((atan2(y - py, x - px) + pi() / 8) / (pi() / 4))::int + 8) % 8 else 8 end h
                from q)
          select l, cx, cy, h, count(distinct (v, w)) n from g
          where abs(cx) < 3000 and abs(cy) < 3000 group by all""").fetchall()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    res = {}
    for l, cx, cy, h, n in rows: res.setdefault(l, []).extend((cx, cy, h, n))
    json.dump(res, open(out, "w"), separators=(",", ":"))
    print("gps roads:", len(res), "lines,", len(rows), "cells")

if __name__ == "__main__":
    main()
