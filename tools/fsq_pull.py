import os,time,sys,json
from concurrent.futures import ThreadPoolExecutor
from huggingface_hub import HfFileSystem
import pyarrow.parquet as pq, pyarrow as pa
fs=HfFileSystem(token=os.environ['HF_TOKEN'])
base='datasets/foursquare/fsq-os-places/release/dt=2026-10-15/places/parquet/'
LA0,LA1,LO0,LO1=-25.65,-25.33,-49.40,-49.18
COLS=['fsq_place_id','name','latitude','longitude','address','locality','date_closed','fsq_category_labels']
def scan(k):
    p=f'{base}places_{k:06d}.parquet'; out=[]
    for attempt in range(3):
        try:
            f=pq.ParquetFile(fs.open(p,'rb',block_size=1<<20)); md=f.metadata; names=f.schema_arrow.names
            ila,ilo=names.index('latitude'),names.index('longitude')
            rgs=[]
            for rg in range(md.num_row_groups):
                r=md.row_group(rg); a=r.column(ila).statistics; b=r.column(ilo).statistics
                if a.max<LA0 or a.min>LA1 or b.max<LO0 or b.min>LO1: continue
                rgs.append(rg)
            for rg in rgs:
                t=f.read_row_group(rg,columns=COLS).to_pylist()
                out+=[x for x in t if x['latitude'] and LA0<=x['latitude']<=LA1 and LO0<=x['longitude']<=LO1]
            return k,len(rgs),out
        except Exception as e:
            err=e; time.sleep(2)
    return k,-1,str(err)[:120]
t=time.time(); allp=[]; read=0
with ThreadPoolExecutor(8) as ex:
    for k,n,res in ex.map(scan,range(100)):
        if n<0: print('FAIL',k,res); continue
        read+=n; allp+=res
for x in allp:
    x['date_closed']=str(x['date_closed']) if x['date_closed'] else None
    x['fsq_category_labels']=list(x['fsq_category_labels'] or [])
json.dump(allp,open('/home/claude/fsq/curitiba.json','w'),ensure_ascii=False)
print('row groups read',read,'places',len(allp),'secs',round(time.time()-t))
