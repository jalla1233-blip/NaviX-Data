#!/usr/bin/env python3
"""Build independently downloadable Bundesland search databases from OSM."""
import os, re, json, sqlite3, hashlib, urllib.request, unicodedata, time, base64
from pathlib import Path
import osmium
from shapely.geometry import Point, shape
from shapely.prepared import prep

PBF=os.environ.get("OSM_PBF","germany-latest.osm.pbf")
OUT=Path("packages")
VERSION=int(os.environ.get("DATA_VERSION","1"))
BATCH=12000
BOUNDARIES=("https://raw.githubusercontent.com/isellsoap/deutschlandGeoJSON/"
            "main/2_bundeslaender/4_niedrig.geo.json")
REGIONS={
 "DE-BW":"Baden-Wuerttemberg","DE-BY":"Bayern","DE-BE":"Berlin",
 "DE-BB":"Brandenburg","DE-HB":"Bremen","DE-HH":"Hamburg",
 "DE-HE":"Hessen","DE-MV":"Mecklenburg-Vorpommern","DE-NI":"Niedersachsen",
 "DE-NW":"Nordrhein-Westfalen","DE-RP":"Rheinland-Pfalz","DE-SL":"Saarland",
 "DE-SN":"Sachsen","DE-ST":"Sachsen-Anhalt","DE-SH":"Schleswig-Holstein",
 "DE-TH":"Thueringen"}
SCHEMA="""CREATE TABLE search_items (
id INTEGER PRIMARY KEY,name TEXT NOT NULL,normalized_name TEXT NOT NULL,
display_name TEXT,category TEXT,lat REAL NOT NULL,lon REAL NOT NULL);"""

def norm(s):
 s=unicodedata.normalize("NFKC",s).casefold()
 return re.sub(r"\s+"," ","".join(c if c.isalnum() else " " for c in s)).strip()
def val(tags,*keys):
 for k in keys:
  v=tags.get(k)
  if v and v.strip(): return v.strip()
 return ""
def cat(t):
 for k in ("place","shop","amenity","tourism","leisure","healthcare","public_transport","railway","office","craft","historic","sport","highway","building"):
  if t.get(k): return k+":"+t.get(k)
 return "place"
def sha(path):
 h=hashlib.sha256()
 with open(path,"rb") as f:
  for b in iter(lambda:f.read(8*1024*1024),b""): h.update(b)
 return h.hexdigest()

STATUS_LAST=0
def publish_status(code, phase, objects=0, records=0, detail="", force=False):
 global STATUS_LAST
 now=time.time()
 if not force and now-STATUS_LAST<60: return
 token=os.environ.get("GH_TOKEN")
 if not token: return
 STATUS_LAST=now
 repo=os.environ.get("GITHUB_REPOSITORY","jalla1233-blip/NaviX-Data")
 branch=os.environ.get("GITHUB_REF_NAME","regional-updates-prep")
 doc={"runId":os.environ.get("GITHUB_RUN_ID",""),"runNumber":os.environ.get("GITHUB_RUN_NUMBER",""),
      "updatedAt":time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime()),
      "state":code,"stateName":REGIONS.get(code,code),"phase":phase,
      "objects":int(objects),"records":int(records),"detail":detail}
 api=f"https://api.github.com/repos/{repo}/contents/build-progress.json"
 headers={"Authorization":"Bearer "+token,"Accept":"application/vnd.github+json",
          "X-GitHub-Api-Version":"2022-11-28","User-Agent":"NaviX-live-progress"}
 try:
  sha0=None
  try:
   req=urllib.request.Request(api+"?ref="+branch,headers=headers)
   with urllib.request.urlopen(req,timeout=20) as response: sha0=json.load(response).get("sha")
  except Exception: pass
  payload={"message":f"Live build status: {code} {phase}",
           "content":base64.b64encode((json.dumps(doc,ensure_ascii=False,indent=2)+"\\n").encode()).decode(),
           "branch":branch}
  if sha0: payload["sha"]=sha0
  req=urllib.request.Request(api,data=json.dumps(payload).encode(),headers={**headers,"Content-Type":"application/json"},method="PUT")
  with urllib.request.urlopen(req,timeout=30): pass
  print(f"LIVE STATUS: {code} | {phase} | objects={objects:,} | records={records:,}",flush=True)
 except Exception as e: print(f"LIVE STATUS WARNING: {e}",flush=True)

class Builder(osmium.SimpleHandler):
 def __init__(self,targets):
  super().__init__(); self.targets=targets
  self.code=next(iter(targets)); self.started=time.time()
  self.buffers={c:[] for c in targets}; self.counts={c:0 for c in targets}; self.seen=0
 def progress(self):
  self.seen+=1
  if self.seen%250000==0:
   total=sum(self.counts.values())+sum(len(x) for x in self.buffers.values())
   elapsed=max(1,int(time.time()-self.started))
   print(f"PROGRESS: {self.code} | {self.seen:,} OSM objects | {total:,} records | {elapsed}s elapsed",flush=True)
   publish_status(self.code,"building",self.seen,total,f"{elapsed}s elapsed")
 def add(self,oid,prefix,t,lat,lon):
  if not (-90<=lat<=90 and -180<=lon<=180): return
  name=val(t,"name","name:de","official_name","short_name","brand","operator")
  street=val(t,"addr:street","addr:place"); house=val(t,"addr:housenumber")
  postcode=val(t,"addr:postcode"); city=val(t,"addr:city","addr:town","addr:village")
  district=val(t,"addr:district","addr:suburb","addr:quarter")
  full=val(t,"addr:full")
  address=" ".join(x for x in (street,house,postcode,city,district) if x)
  if not name: name=full or address
  if not name: return
  parts=[name,val(t,"name","name:de","official_name"),val(t,"brand"),
         val(t,"brand:en"),val(t,"operator"),val(t,"alt_name"),
         val(t,"short_name"),full,street,house,postcode,city,district,val(t,"addr:state")]
  searchable=norm(" ".join(x for x in parts if x))
  display=name+((", "+address) if address and address.casefold() not in name.casefold() else "")
  row=(int(oid)+prefix,name,searchable,display,cat(t),float(lat),float(lon))
  point=Point(float(lon),float(lat))
  for code,target in self.targets.items():
   minx,miny,maxx,maxy,prepared,conn=target
   if minx<=lon<=maxx and miny<=lat<=maxy and prepared.covers(point):
    buf=self.buffers[code]; buf.append(row)
    if len(buf)>=BATCH: self.flush(code)
    return
 def flush(self,code):
  rows=self.buffers[code]
  if rows:
   self.targets[code][5].executemany("INSERT OR REPLACE INTO search_items VALUES (?,?,?,?,?,?,?)",rows)
   self.counts[code]+=len(rows); rows.clear()
 def node(self,n):
  self.progress()
  if n.location.valid(): self.add(n.id,0,n.tags,n.location.lat,n.location.lon)
 def way(self,w):
  self.progress(); la=lo=0.0; count=0
  for nd in w.nodes:
   if nd.location.valid(): la+=nd.lat; lo+=nd.lon; count+=1
  if count: self.add(w.id,2000000000000000,w.tags,la/count,lo/count)

def main():
 selected=os.environ.get("REGIONS","ALL").strip()
 codes=list(REGIONS) if selected.upper() in ("","ALL") else [x.strip() for x in selected.split(",") if x.strip()]
 if not codes or set(codes)-set(REGIONS): raise RuntimeError("Invalid REGIONS selection: "+selected)
 req=urllib.request.Request(BOUNDARIES,headers={"User-Agent":"NaviX-Regional-Builder/1.0"})
 with urllib.request.urlopen(req,timeout=90) as r: geo=json.load(r)
 features={f.get("properties",{}).get("id"):f for f in geo.get("features",[])}
 # Geofabrik publishes a smaller extract for every Bundesland. Parsing only
 # the selected state's extract avoids scanning the entire Germany PBF.
 slugs={
  "DE-BW":"baden-wuerttemberg","DE-BY":"bayern","DE-BE":"berlin",
  "DE-BB":"brandenburg","DE-HB":"bremen","DE-HH":"hamburg",
  "DE-HE":"hessen","DE-MV":"mecklenburg-vorpommern","DE-NI":"niedersachsen",
  "DE-NW":"nordrhein-westfalen","DE-RP":"rheinland-pfalz","DE-SL":"saarland",
  "DE-SN":"sachsen","DE-ST":"sachsen-anhalt","DE-SH":"schleswig-holstein",
  "DE-TH":"thueringen"}
 OUT.mkdir(exist_ok=True)
 generated={}
 for code in codes:
  feature=features.get(code)
  if feature is None: raise RuntimeError("Boundary not found for "+code)
  polygon=shape(feature["geometry"]); minx,miny,maxx,maxy=polygon.bounds
  path=OUT/(code+".sqlite")
  if path.exists(): path.unlink()
  conn=sqlite3.connect(str(path))
  conn.execute("PRAGMA journal_mode=OFF"); conn.execute("PRAGMA synchronous=OFF")
  conn.execute("PRAGMA temp_store=MEMORY"); conn.execute("PRAGMA cache_size=-100000")
  conn.executescript(SCHEMA)
  targets={code:(minx,miny,maxx,maxy,prep(polygon),conn)}
  pbf=os.environ.get("OSM_PBF") if len(codes)==1 else None
  print(f"\n========== START {code} ({REGIONS[code]}) ==========",flush=True)
  publish_status(code,"starting",force=True)
  if not pbf:
   pbf=f"{code}.osm.pbf"
   if not os.path.exists(pbf):
    url=f"https://download.geofabrik.de/europe/germany/{slugs[code]}-latest.osm.pbf"
    print("Downloading state extract "+url,flush=True)
    req=urllib.request.Request(url,headers={"User-Agent":"NaviX-Regional-Builder/1.0"})
    with urllib.request.urlopen(req,timeout=180) as response, open(pbf,"wb") as out:
     total=int(response.headers.get("Content-Length",0) or 0); downloaded=0; last=0
     while True:
      chunk=response.read(8*1024*1024)
      if not chunk: break
      out.write(chunk); downloaded+=len(chunk)
      if time.time()-last>=10:
       pct=(downloaded*100//total) if total else 0
       print(f"DOWNLOAD: {code} | {downloaded:,}/{total:,} bytes | {pct}%",flush=True)
       publish_status(code,"downloading",0,0,f"{downloaded} / {total} bytes ({pct}%)")
       last=time.time()
     print(f"DOWNLOAD COMPLETE: {code} | {downloaded:,} bytes",flush=True)
  if not os.path.exists(pbf): raise RuntimeError("OSM extract not found: "+pbf)
  builder=Builder(targets)
  print(f"PARSING START: {code} | file={pbf} | size={Path(pbf).stat().st_size:,} bytes",flush=True)
  parse_started=time.time()
  builder.apply_file(pbf,locations=True)
  print(f"PARSING COMPLETE: {code} | objects={builder.seen:,} | parse_seconds={int(time.time()-parse_started)}",flush=True)
  publish_status(code,"indexing",builder.seen,builder.counts[code],force=True)
  builder.flush(code)
  count=conn.execute("SELECT COUNT(*) FROM search_items").fetchone()[0]
  print(f"Indexing {code}: {count:,} rows",flush=True)
  conn.execute("CREATE INDEX idx_search_items_normalized_name ON search_items(normalized_name)")
  conn.execute("CREATE INDEX idx_search_items_category ON search_items(category)")
  conn.execute("CREATE INDEX idx_search_items_coordinates ON search_items(lat,lon)")
  conn.execute("ANALYZE"); conn.commit()
  integrity=conn.execute("PRAGMA integrity_check").fetchone()[0]; conn.close()
  if integrity!="ok" or count==0: raise RuntimeError(f"{code}: integrity={integrity}, rows={count}")
  print(f"========== FINISHED {code} | rows={count:,} | sqlite_bytes={path.stat().st_size:,} | integrity={integrity} ==========\n",flush=True)
  publish_status(code,"finished",builder.seen,count,force=True)
  generated[code]={"regionCode":code,"name":REGIONS[code],"version":VERSION,
   "file":f"regions/{code}.sqlite","compression":"gzip","sha256":sha(path),
   "sizeBytes":path.stat().st_size,"records":count,
   "attribution":"© OpenStreetMap contributors, ODbL-1.0",
   "downloadUrl":f"https://github.com/jalla1233-blip/NaviX-Data/releases/download/regional-search-data/{code}.sqlite.gz"}
 with open("regions.generated.json","w",encoding="utf-8") as f:
  json.dump(generated,f,ensure_ascii=False,indent=2); f.write("\n")
 print("Validated: "+", ".join(codes),flush=True)
 publish_status("DE","all_regions_built",0,sum(x["records"] for x in generated.values()),", ".join(codes),force=True)

if __name__=="__main__": main()
