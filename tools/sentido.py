"""Learn which timetable direction is IDA and which is VOLTA in URBS's live feed, by watching buses move for ~11 minutes.
The feed marks each bus IDA/VOLTA; the timetable names directions by destination. Results merge into tools/data/sentido.json
(key: line|destination|first stop name), which update.py copies into data.json. Run now and then (lines change rarely).
Usage: python3 -I sentido.py <data.json> <sentido.json>"""
import json, math, time, urllib.request, collections, sys
d=json.load(open(sys.argv[1]))
LAT0,LON0=-25.4296,-49.2713; KX=111320*math.cos(math.radians(LAT0)); KY=110540
R=d['routes']; S=d['stops']; SX=[(lo/1e5-LON0)*KX for lo in S['lo']]; SY=[(la/1e5-LAT0)*KY for la in S['la']]
codes=sorted({r[0] for r in R if not isinstance(r[6],list)})
pats_by=collections.defaultdict(list)
for pi,P in enumerate(d['pats']):
  if not isinstance(R[P[0]][6],list): pats_by[R[P[0]][0]].append(pi)
def proj(pi,x,y):
  st=d['pats'][pi][2]; best=None
  for i in range(len(st)-1):
    ax,ay,bx,by=SX[st[i]],SY[st[i]],SX[st[i+1]],SY[st[i+1]]; dx,dy=bx-ax,by-ay; L2=dx*dx+dy*dy
    if L2<25: continue
    t=max(0,min(1,((x-ax)*dx+(y-ay)*dy)/L2)); dd=math.hypot(ax+dx*t-x,ay+dy*t-y)
    if best is None or dd<best[0]: best=(dd,dx/math.sqrt(L2),dy/math.sqrt(L2))
  return best
last={}; votes=collections.defaultdict(lambda: collections.Counter())
U='https://rota-curitiba.arthurpims.workers.dev/live?l='
for rnd in range(22):
  t0=time.time()
  for i in range(0,len(codes),40):
    try: j=json.loads(urllib.request.urlopen(urllib.request.Request(U+','.join(codes[i:i+40]),headers={'User-Agent':'Mozilla/5.0 rota-curitiba-tools','Origin':'https://arthurpmm.github.io'}),timeout=30).read())
    except Exception as e: print('err',e); continue
    for b in j.get('b',[]):
      bid,line,la,lo,dthr,st,sent=b[:7]; x=(lo-LON0)*KX; y=(la-LAT0)*KY
      if sent not in ('IDA','VOLTA'): continue
      p=last.get(bid)
      if p and p[2]==sent and math.hypot(x-p[0],y-p[1])>25:
        hx,hy=(x-p[0]),(y-p[1]); hl=math.hypot(hx,hy); hx/=hl; hy/=hl
        for pi in pats_by.get(line,[]):
          pr=proj(pi,(x+p[0])/2,(y+p[1])/2)
          if not pr or pr[0]>40: continue
          c=hx*pr[1]+hy*pr[2]
          if c>0.7: votes[pi][sent]+=1
          elif c<-0.7: votes[pi]['IDA' if sent=='VOLTA' else 'VOLTA']+=1
      last[bid]=(x,y,sent)
  print(rnd,len(votes),flush=True); time.sleep(max(0,30-(time.time()-t0)))
out={}
for pi,v in votes.items():
  a=v['IDA']-v['VOLTA']
  if abs(a)>=2 and min(v['IDA'],v['VOLTA'])*4<=max(v['IDA'],v['VOLTA']):
    P=d['pats'][pi]; out[R[P[0]][0]+'|'+P[1]+'|'+S['n'][P[2][0]]]='I' if a>0 else 'V'
old={}
try: old=json.load(open(sys.argv[2]))
except Exception: pass
old.update(out); json.dump(old,open(sys.argv[2],'w'),ensure_ascii=False,indent=0, sort_keys=True)
amb=sum(1 for v in votes.values() if abs(v['IDA']-v['VOLTA'])<2 or min(v['IDA'],v['VOLTA'])*4>max(v['IDA'],v['VOLTA']))
print('patterns with votes',len(votes),'decided',len(out),'ambiguous',amb,'urbs patterns',sum(len(x) for x in pats_by.values()))
