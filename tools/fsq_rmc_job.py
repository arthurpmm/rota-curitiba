"""Hugging Face Job: Foursquare Open Source Places for the metropolitan area around Curitiba (outside the city box
already covered by fsq_pull.py). Saves fsq_rmc.json.gz to a private dataset of the job's account and prints a
short-lived download link for it.  Run with HF_TOKEN as a secret."""
import gzip, json, os, time, requests
from concurrent.futures import ThreadPoolExecutor
from huggingface_hub import HfFileSystem, HfApi
import pyarrow.parquet as pq
TOK = os.environ["HF_TOKEN"]
fs = HfFileSystem(token=TOK)
base = "datasets/foursquare/fsq-os-places/release/dt=2026-10-15/places/parquet/"
LA0, LA1, LO0, LO1 = -26.12, -24.95, -49.82, -48.79           # metropolitan area
CA0, CA1, CO0, CO1 = -25.65, -25.33, -49.40, -49.18           # Curitiba box, already in the app
COLS = ["fsq_place_id", "name", "latitude", "longitude", "address", "locality", "date_closed", "fsq_category_labels"]
def inside(x): return x["latitude"] and LA0 <= x["latitude"] <= LA1 and LO0 <= x["longitude"] <= LO1 and not (CA0 <= x["latitude"] <= CA1 and CO0 <= x["longitude"] <= CO1)
def scan(k):
    p = f"{base}places_{k:06d}.parquet"
    for a in range(3):
        try:
            f = pq.ParquetFile(fs.open(p, "rb", block_size=1 << 20)); md = f.metadata; nm = f.schema_arrow.names
            ila, ilo = nm.index("latitude"), nm.index("longitude"); out = []; n = 0
            for rg in range(md.num_row_groups):
                r = md.row_group(rg); s1 = r.column(ila).statistics; s2 = r.column(ilo).statistics
                if s1.max < LA0 or s1.min > LA1 or s2.max < LO0 or s2.min > LO1: continue
                n += 1; out += [x for x in f.read_row_group(rg, columns=COLS).to_pylist() if inside(x)]
            return k, n, out
        except Exception as e:
            err = e; time.sleep(3)
    return k, -1, str(err)[:150]
t = time.time(); allp = []; groups = 0
with ThreadPoolExecutor(8) as ex:
    for k, n, res in ex.map(scan, range(100)):
        if n < 0: print("FAIL", k, res, flush=True); continue
        groups += n; allp += res
for x in allp:
    x["date_closed"] = str(x["date_closed"]) if x["date_closed"] else None
    x["fsq_category_labels"] = list(x["fsq_category_labels"] or [])
data = gzip.compress(json.dumps(allp, ensure_ascii=False).encode())
print("row groups", groups, "places", len(allp), "gz bytes", len(data), "secs", round(time.time() - t), flush=True)
api = HfApi(token=TOK); me = api.whoami()["name"]; repo = f"{me}/rota-curitiba-fsq-rmc"
api.create_repo(repo, repo_type="dataset", private=True, exist_ok=True)
api.upload_file(path_or_fileobj=data, path_in_repo="fsq_rmc.json.gz", repo_id=repo, repo_type="dataset")
r = requests.get(f"https://huggingface.co/datasets/{repo}/resolve/main/fsq_rmc.json.gz", headers={"Authorization": f"Bearer {TOK}"}, allow_redirects=False)
print("STATUS", r.status_code); print("URL", r.headers.get("Location"), flush=True)
