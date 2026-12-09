"""Download, for each metropolitan city around Curitiba (OpenStreetMap, Overpass mirror): addresses + named streets,
places (amenity/shop/tourism/leisure/healthcare) and all walkable ways. Inputs for rmc_addr.py, rmc_places.py and walk2.py.
Usage: python3 -I rmc_fetch.py   (writes /tmp/rmc/m/; needs /tmp/rmc/muni.json from an admin_level=8 query)"""
import json,urllib.request,urllib.parse,os,time,concurrent.futures
U='https://maps.mail.ru/osm/tools/overpass/api/interpreter'
SKIP={'Curitiba','Joinville','Ponta Grossa','Castro','Guaratuba','Garuva','Campo Alegre','Palmeira','Porto Amazonas','Antonina','Morretes','Mafra','Campo do Tenente'}
M=[(x['tags']['name'],x['id']) for x in json.load(open('/tmp/rmc/muni.json'))['elements'] if x['tags']['name'] not in SKIP]
Q={'addr':'[out:csv(name,"addr:street","addr:housenumber",::lat,::lon;false;"|")][timeout:300];area({a})->.a;(nwr["addr:housenumber"]["addr:street"](area.a);way["highway"]["name"](area.a););out center;',
   'poi':'[out:csv(name,amenity,shop,tourism,leisure,healthcare,cuisine,"addr:street","addr:housenumber",::lat,::lon;false;"|")][timeout:300];area({a})->.a;(nwr["name"]["amenity"](area.a);nwr["name"]["shop"](area.a);nwr["name"]["tourism"](area.a);nwr["name"]["leisure"](area.a);nwr["name"]["healthcare"](area.a););out center;',
   'walk':'[out:json][timeout:300];area({a})->.a;(way["highway"](area.a);way["place"="square"](area.a);way["area"="yes"]["highway"="pedestrian"](area.a););out geom;'}
def run(job):
  (nm,rid),k=job; fn=f'/tmp/rmc/m/{k}_{rid}.{"json" if k=="walk" else "txt"}'
  if os.path.exists(fn) and os.path.getsize(fn)>0: return nm,k,'cached'
  q=Q[k].format(a=3600000000+rid)
  for i in range(4):
    try:
      r=urllib.request.urlopen(urllib.request.Request(U,data=urllib.parse.urlencode({'data':q}).encode(),headers={'User-Agent':'rota-curitiba'}),timeout=400).read()
      if k=='walk': json.loads(r)
      open(fn,'wb').write(r); return nm,k,len(r)
    except Exception as e: err=e; time.sleep(10+10*i)
  return nm,k,'FAIL '+str(err)[:80]
jobs=[(m,k) for m in M for k in Q]
with concurrent.futures.ThreadPoolExecutor(3) as ex:
  for r in ex.map(run,jobs): print(*r,flush=True)
json.dump(M,open('/tmp/rmc/m/munis.json','w'),ensure_ascii=False)
