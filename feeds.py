"""Public-source adapters. External data never becomes simulated business revenue."""
import csv
import io
import json
import math
import os
import ssl
import certifi
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

SOURCES = {
    'weather': {'name': 'Open-Meteo', 'kind': 'Current model-based weather', 'interval': 60, 'url': 'https://open-meteo.com/', 'description': 'New York · current conditions and hourly forecast. Provider current values are 15-minute model estimates.'},
    'census': {'name': 'US Census', 'kind': 'Annual demographic release', 'interval': 86400, 'url': 'https://www.census.gov/data/developers.html', 'description': '2024 ACS 1-year population estimates for all US states. Published statistics, not a live population counter.'},
    'fred': {'name': 'FRED', 'kind': 'Monthly economic release', 'interval': 3600, 'url': 'https://fred.stlouisfed.org/series/UNRATE', 'description': 'US unemployment rate (UNRATE), percent, seasonally adjusted. Public CSV download.'},
    'products': {'name': 'Open Food Facts', 'kind': 'Public product record', 'interval': 3600, 'url': 'https://world.openfoodfacts.org/', 'description': 'Example barcode 3017620422003. Community-maintained product data; not your inventory.'},
    'sec': {'name': 'SEC EDGAR', 'kind': 'Company filing updates', 'interval': 600, 'url': 'https://www.sec.gov/edgar', 'description': 'Apple Inc. · most recent SEC submissions. Filing metadata, not document RAG.'},
    'retail': {'name': 'UCI Online Retail', 'kind': 'Historical dataset · 2010–2011', 'interval': 604800, 'url': 'https://archive.ics.uci.edu/dataset/352/online+retail', 'description': 'Historical UK retail transactions. Never counted as current sales. Chen (2015), CC BY 4.0.'}
}
MAX_RESPONSE = 32 * 1024 * 1024

class SetupRequired(Exception):
    pass

def request_bytes(url, headers=None, limit=MAX_RESPONSE):
    req = urllib.request.Request(url, headers=headers or {'User-Agent': 'NexusAI/0.2 (local educational data dashboard)'})
    with urllib.request.urlopen(req, timeout=30, context=ssl.create_default_context(cafile=certifi.where())) as response:
        body = response.read(limit + 1)
    if len(body) > limit:
        raise ValueError('Source response exceeded the configured size limit')
    return body

def get_json(url, headers=None):
    return json.loads(request_bytes(url, headers))

def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError('Source returned a missing or invalid numeric value')
    return value

def weather():
    params = urllib.parse.urlencode({'latitude':40.7128, 'longitude':-74.0060, 'current':'temperature_2m,relative_humidity_2m,precipitation,wind_speed_10m', 'hourly':'temperature_2m,precipitation_probability', 'forecast_days':2, 'timezone':'UTC'})
    raw = get_json('https://api.open-meteo.com/v1/forecast?' + params)
    c = raw['current']
    current = {key:number(c[key]) for key in ('temperature_2m','relative_humidity_2m','precipitation','wind_speed_10m')}
    current['time'] = c['time'] + 'Z'
    current['interval'] = c['interval']
    hourly = raw['hourly']
    points = [{'time':t+'Z', 'temperature':number(v), 'rain_probability':number(r)} for t,v,r in zip(hourly['time'],hourly['temperature_2m'],hourly['precipitation_probability']) if t >= c['time'][:13] + ':00'][:24]
    return {'location':'New York', 'current':current, 'hourly':points, 'units':raw['current_units'], 'source_date':current['time']}

def census():
    params = {'get':'NAME,B01003_001E','for':'state:*'}
    key = os.environ.get('CENSUS_API_KEY')
    if not key: raise SetupRequired('Census requires its own API key. Set CENSUS_API_KEY in .env.local and restart. Your Gemini key cannot be used here.')
    params['key'] = key
    raw = get_json('https://api.census.gov/data/2024/acs/acs1?' + urllib.parse.urlencode(params))
    rows = [dict(zip(raw[0], row)) for row in raw[1:]]
    states = sorted([{'name':r['NAME'],'population':int(r['B01003_001E'])} for r in rows if r['state'] != '72'], key=lambda r:r['population'], reverse=True)
    if not states: raise ValueError('Census returned no state estimates')
    return {'year':2024,'states':states,'total_population':sum(s['population'] for s in states),'source_date':'2024 annual estimates'}

def fred():
    text = request_bytes('https://fred.stlouisfed.org/graph/fredgraph.csv?id=UNRATE').decode('utf-8-sig')
    rows = list(csv.DictReader(io.StringIO(text)))
    points = []
    for row in rows:
        value = row.get('UNRATE')
        if value and value != '.':
            points.append({'date':row.get('observation_date') or row.get('DATE'), 'value':number(float(value))})
    if not points: raise ValueError('FRED returned no unemployment observations')
    return {'series':'UNRATE','title':'US unemployment rate','unit':'%','points':points[-24:],'latest':points[-1],'source_date':points[-1]['date']}

def products():
    raw = get_json('https://world.openfoodfacts.org/api/v2/product/3017620422003.json?fields=code,product_name,brands,nutriscore_grade,nutriments,last_modified_t')
    if raw.get('status') != 1: raise ValueError('Open Food Facts product was not found')
    p=raw['product']
    stamp=p.get('last_modified_t')
    return {'barcode':p.get('code','3017620422003'),'name':p.get('product_name','Unnamed product'),'brand':p.get('brands','Unknown'),'nutrition_grade':p.get('nutriscore_grade','unavailable'),'sugars_100g':p.get('nutriments',{}).get('sugars_100g'),'source_date':datetime.fromtimestamp(stamp,timezone.utc).isoformat() if stamp else 'Not supplied','record_url':'https://world.openfoodfacts.org/product/3017620422003'}

def sec():
    identity=os.environ.get('SEC_USER_AGENT','')
    if '@' not in identity:
        raise SetupRequired('Set SEC_USER_AGENT to your application name and contact email, as required by SEC fair-access guidance.')
    raw=get_json('https://data.sec.gov/submissions/CIK0000320193.json', {'User-Agent':identity,'Accept':'application/json'})
    recent=raw['filings']['recent']
    filings=[]
    for date,form,accession,document in list(zip(recent['filingDate'],recent['form'],recent['accessionNumber'],recent['primaryDocument']))[:8]:
        filings.append({'date':date,'form':form,'accession':accession,'url':'https://www.sec.gov/Archives/edgar/data/320193/'+accession.replace('-','')+'/'+urllib.parse.quote(document,safe='')})
    return {'company':raw['name'],'filings':filings,'source_date':filings[0]['date'] if filings else 'No filings'}

def retail():
    from retail_import import load_retail_summary
    return load_retail_summary(request_bytes)

FETCHERS={'weather':weather,'census':census,'fred':fred,'products':products,'sec':sec,'retail':retail}

class FeedManager:
    def __init__(self, connect, lock):
        self.connect=connect
        self.lock=lock
        self.stop_event=threading.Event()
        self.active=set()
        with self.lock,self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS feeds(id TEXT PRIMARY KEY,payload TEXT,success REAL,attempt REAL,error TEXT,status TEXT)')
    def refresh(self, source):
        with self.lock:
            if source in self.active: return
            self.active.add(source)
        try:
            stamp=time.time()
            with self.lock,self.connect() as db:
                db.execute("INSERT INTO feeds VALUES(?,NULL,NULL,?,NULL,'loading') ON CONFLICT(id) DO UPDATE SET attempt=excluded.attempt,status='loading'",(source,stamp))
            try:
                payload=FETCHERS[source]()
                serialized=json.dumps(payload,allow_nan=False)
                with self.lock,self.connect() as db:
                    db.execute("UPDATE feeds SET payload=?,success=?,error=NULL,status='ok' WHERE id=?",(serialized,time.time(),source))
            except Exception as exc:
                if isinstance(exc,SetupRequired): message=str(exc)
                elif isinstance(exc,urllib.error.HTTPError): message=f'Source returned HTTP {exc.code}. Check provider access requirements.'
                elif isinstance(exc,urllib.error.URLError): message='Network or TLS connection failed. The previous successful data, if any, is retained.'
                else: message=f'Source refresh failed ({type(exc).__name__}). No substitute data was generated.'
                with self.lock,self.connect() as db:
                    db.execute('UPDATE feeds SET error=?,status=? WHERE id=?',(message,'setup' if isinstance(exc,SetupRequired) else 'error',source))
                print(f'[source:{source}] {message}',flush=True)
        finally:
            with self.lock: self.active.discard(source)
    def snapshots(self):
        with self.lock,self.connect() as db:
            rows={r['id']:dict(r) for r in db.execute('SELECT * FROM feeds')}
        result=[]
        for sid,meta in SOURCES.items():
            row=rows.get(sid,{})
            last=row.get('success')
            stale=bool(last and time.time()-last > meta['interval']*2)
            result.append({'id':sid,**meta,'status':row.get('status','waiting'),'stale':stale,'last_success':datetime.fromtimestamp(last,timezone.utc).isoformat() if last else None,'last_attempt':datetime.fromtimestamp(row['attempt'],timezone.utc).isoformat() if row.get('attempt') else None,'error':row.get('error'),'data':json.loads(row['payload']) if row.get('payload') else None})
        return result
    def worker(self,source):
        while not self.stop_event.is_set():
            self.refresh(source)
            self.stop_event.wait(SOURCES[source]['interval'])
    def start(self):
        for source in SOURCES:
            threading.Thread(target=self.worker,args=(source,),daemon=True,name='feed-'+source).start()
