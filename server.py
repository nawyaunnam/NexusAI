"""NexusAI local operations MVP. Python 3.9+, no third-party dependencies."""
import argparse
import contextlib
import json
import os
import random
import sqlite3
import statistics
import threading
import time
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LOCK = threading.RLock()
DB = ROOT / 'nexusai.db'
MODE = 'demo'
TOKEN = ''
FEEDS = None
PRODUCTS = [('SKU-101', 'Wireless headphones', 79, 180), ('SKU-102', 'Smart desk lamp', 49, 140), ('SKU-103', 'Travel backpack', 89, 220), ('SKU-104', 'USB-C hub', 39, 120)]

def now():
    return datetime.now(timezone.utc).isoformat()

@contextlib.contextmanager
def connect():
    con = sqlite3.connect(DB, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        with con:
            yield con
    finally:
        con.close()

def init(seed=None):
    with LOCK, connect() as db:
        db.executescript('''
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS products(sku TEXT PRIMARY KEY,name TEXT,price REAL,stock INTEGER);
        CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY,sku TEXT,quantity INTEGER,amount REAL,source TEXT,created TEXT,epoch REAL);
        CREATE TABLE IF NOT EXISTS alerts(id TEXT PRIMARY KEY,kind TEXT,message TEXT,created TEXT);
        CREATE TABLE IF NOT EXISTS decisions(id TEXT PRIMARY KEY,sku TEXT,quantity INTEGER,reason TEXT,status TEXT,created TEXT,updated TEXT);
        CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,action TEXT,detail TEXT,created TEXT);
        ''')
        if seed if seed is not None else MODE == 'demo':
            db.executemany('INSERT OR IGNORE INTO products VALUES(?,?,?,?)', PRODUCTS)

def ingest(payload, source):
    sku = payload.get('sku')
    qty = payload.get('quantity')
    eid = payload.get('id')
    if not isinstance(eid, str) or not 1 <= len(eid) <= 100:
        raise ValueError('id must be a unique string of 1–100 characters')
    if isinstance(qty, bool) or not isinstance(qty, int) or not 1 <= qty <= 1000:
        raise ValueError('quantity must be an integer from 1 to 1000')
    with LOCK, connect() as db:
        old = db.execute('SELECT * FROM events WHERE id=?', (eid,)).fetchone()
        if old:
            if old['sku'] != sku or old['quantity'] != qty or old['source'] != source:
                raise ValueError('id already exists with a different transaction')
            return {'id': eid, 'duplicate': True}
        p = db.execute('SELECT * FROM products WHERE sku=?', (sku,)).fetchone()
        if not p:
            raise ValueError('unknown SKU')
        if qty > p['stock']:
            raise ValueError('insufficient stock')
        previous = [r[0] for r in db.execute('SELECT quantity FROM events WHERE sku=? ORDER BY epoch DESC LIMIT 50', (sku,))]
        anomaly = len(previous) >= 10 and qty > statistics.mean(previous) + 3 * max(statistics.pstdev(previous), 1)
        db.execute('INSERT INTO events VALUES(?,?,?,?,?,?,?)', (eid, sku, qty, round(qty * p['price'], 2), source, now(), time.time()))
        stock = p['stock'] - qty
        db.execute('UPDATE products SET stock=? WHERE sku=?', (stock, sku))
        if anomaly:
            db.execute('INSERT INTO alerts VALUES(?,?,?,?)', (str(uuid.uuid4()), 'Unusual quantity', f'{p["name"]}: {qty} units exceeds the rolling 3-sigma threshold. Review required; this is not a fraud determination.', now()))
        if stock < 60:
            active = db.execute("SELECT id FROM decisions WHERE sku=? AND status IN ('pending','review','approved')", (sku,)).fetchone()
            if not active:
                did = str(uuid.uuid4())
                db.execute('INSERT INTO decisions VALUES(?,?,?,?,?,?,?)', (did, sku, 200, f'{p["name"]} has {stock} units left, below the 60-unit threshold. Proposed replenishment: 200 units.', 'pending', now(), now()))
                db.execute('INSERT INTO alerts VALUES(?,?,?,?)', (str(uuid.uuid4()), 'Low inventory', f'{p["name"]}: replenishment recommendation created.', now()))
        return {'id': eid, 'duplicate': False}

def decide(did, action):
    statuses = {'approve': 'approved', 'review': 'review', 'reject': 'rejected'}
    if action not in statuses:
        raise ValueError('action must be approve, review, or reject')
    with LOCK, connect() as db:
        row = db.execute('SELECT * FROM decisions WHERE id=?', (did,)).fetchone()
        if not row:
            raise ValueError('recommendation not found')
        status = statuses[action]
        if row['status'] == status:
            return {'status': status}
        if row['status'] not in ('pending', 'review'):
            raise ValueError('recommendation already finalized')
        db.execute('UPDATE decisions SET status=?,updated=? WHERE id=?', (status, now(), did))
        db.execute('INSERT INTO audit(action,detail,created) VALUES(?,?,?)', (action, f'{did}: {row["quantity"]} units of {row["sku"]}. Approval recorded only; no supplier order sent.', now()))
        return {'status': status}

def snapshot():
    with LOCK, connect() as db:
        events = [dict(r) for r in db.execute('SELECT * FROM events ORDER BY epoch DESC LIMIT 30')]
        products = [dict(r) for r in db.execute('SELECT * FROM products')]
        totals = dict(db.execute('SELECT COUNT(*) transactions,COALESCE(SUM(amount),0) revenue,COALESCE(SUM(quantity),0) units FROM events').fetchone())
        current = int(time.time() // 10) * 10
        rows = db.execute('SELECT CAST(epoch/10 AS INTEGER)*10 bucket,SUM(quantity) units FROM events WHERE epoch>=? GROUP BY bucket', (current - 190,)).fetchall()
        counts = {int(r['bucket']): r['units'] for r in rows}
        # Exclude the in-progress bucket from the baseline forecast and backtest.
        series = [counts.get(current - i * 10, 0) for i in range(19, 0, -1)]
        predicted = [None if i < 3 else round(statistics.mean(series[i-3:i]), 1) for i in range(len(series))]
        errors = [abs(series[i] - predicted[i]) for i in range(3, len(series))]
        return {'feeds': FEEDS.snapshots() if FEEDS else [], 'copilot': __import__('copilot').status(), 'time': now(), 'mode': MODE, 'totals': totals, 'products': products, 'events': events,
                'alerts': [dict(r) for r in db.execute('SELECT * FROM alerts ORDER BY created DESC LIMIT 15')],
                'decisions': [dict(r) for r in db.execute('SELECT d.*,p.name FROM decisions d JOIN products p USING(sku) ORDER BY created DESC LIMIT 20')],
                'audit': [dict(r) for r in db.execute('SELECT * FROM audit ORDER BY id DESC LIMIT 15')],
                'forecast': {'actual': series, 'predicted': predicted, 'next': round(statistics.mean(series[-3:]), 1), 'mae': round(statistics.mean(errors), 2), 'interval_seconds': 10, 'method': '3-window moving average', 'warmup': db.execute('SELECT MIN(epoch) FROM events').fetchone()[0] is None or time.time() - (db.execute('SELECT MIN(epoch) FROM events').fetchone()[0] or time.time()) < 190}}

def answer(question):
    s = snapshot()
    q = question.lower()
    if any(x in q for x in ('stock', 'inventory', 'order', 'risk')):
        low = [f'{p["name"]}: {p["stock"]} units' for p in s['products'] if p['stock'] < 60]
        result = 'Below the 60-unit threshold: ' + '; '.join(low) if low else 'All products are above the 60-unit inventory threshold.'
    elif any(x in q for x in ('forecast', 'demand', 'predict')):
        result = f'The moving-average baseline predicts {s["forecast"]["next"]} units in the next 10-second window. This is a short-window statistical baseline, not a trained ML model.'
    elif any(x in q for x in ('revenue', 'sales', 'transaction')):
        result = f'Recorded revenue is ${s["totals"]["revenue"]:,.2f} across {s["totals"]["transactions"]} transactions and {s["totals"]["units"]} units.'
    else:
        result = 'I can summarize recorded revenue, transactions, inventory risk, and the demand forecast. Try “Which inventory is at risk?”'
    return {'answer': result, 'source': f'SQLite operations snapshot at {s["time"]}', 'engine': 'Deterministic query assistant; no LLM connected'}

class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def log_message(self, fmt, *args):
        pass
    def send_json(self, data, status=200):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        if self.headers.get('Host', '').split(':')[0] not in ('127.0.0.1', 'localhost'):
            return self.send_json({'error': 'invalid host'}, 403)
        if self.path == '/favicon.ico':
            self.send_response(204)
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        if self.path == '/api/health':
            return self.send_json({'status': 'ok', 'mode': MODE})
        if self.path == '/api/sources':
            return self.send_json(FEEDS.snapshots() if FEEDS else [])
        if self.path == '/api/snapshot':
            return self.send_json(snapshot())
        if self.path == '/api/stream':
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Cache-Control', 'no-cache')
            self.send_header('Connection', 'close')
            self.end_headers()
            try:
                while True:
                    self.wfile.write(('data: ' + json.dumps(snapshot()) + '\n\n').encode())
                    self.wfile.flush()
                    time.sleep(2)
            except (BrokenPipeError, ConnectionResetError):
                return
        files = {'/': ('index.html', 'text/html'), '/app.js': ('app.js', 'text/javascript'), '/style.css': ('style.css', 'text/css')}
        if self.path not in files:
            return self.send_json({'error': 'not found'}, 404)
        name, mime = files[self.path]
        body = (ROOT / 'static' / name).read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', mime + '; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)
    def do_POST(self):
        # Browser mutations must originate from this host; API ingestion uses a token.
        if self.headers.get('Host', '').split(':')[0] not in ('127.0.0.1', 'localhost'):
            return self.send_json({'error': 'invalid host'}, 403)
        origin = self.headers.get('Origin')
        if origin and origin != 'http://' + self.headers.get('Host', ''):
            return self.send_json({'error': 'cross-origin mutation rejected'}, 403)
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 8192:
                return self.send_json({'error': 'body must be 1–8192 bytes'}, 400)
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError('JSON object required')
            if self.path == '/api/events':
                if MODE != 'live':
                    return self.send_json({'error': 'restart with --mode live to ingest real transactions'}, 409)
                if not TOKEN or self.headers.get('Authorization') != 'Bearer ' + TOKEN:
                    return self.send_json({'error': 'invalid ingest token'}, 401)
                return self.send_json(ingest(data, 'external'))
            if self.path == '/api/decisions':
                return self.send_json(decide(data.get('id'), data.get('action')))
            if self.path == '/api/copilot':
                if not isinstance(data.get('question'), str) or not 1 <= len(data['question'].strip()) <= 1000:
                    raise ValueError('question must contain 1–1000 characters')
                from copilot import generate
                return self.send_json(generate(data['question'], snapshot()))
            return self.send_json({'error': 'not found'}, 404)
        except (ValueError, TypeError) as exc:
            return self.send_json({'error': str(exc)}, 400)

def generator():
    while True:
        with LOCK, connect() as db:
            available = db.execute('SELECT sku,stock FROM products WHERE stock>0').fetchall()
        if available:
            p = random.choice(available)
            try:
                ingest({'id': str(uuid.uuid4()), 'sku': p['sku'], 'quantity': min(p['stock'], random.choice([1, 2, 3, 4, 15]))}, 'simulated')
            except ValueError:
                pass
        time.sleep(2)

def load_local_env():
    path = ROOT / '.env.local'
    if path.exists():
        for line in path.read_text().splitlines():
            if line.strip() and not line.lstrip().startswith('#') and '=' in line:
                name, value = line.split('=', 1)
                os.environ.setdefault(name.strip(), value.strip().strip("\"'"))

if __name__ == '__main__':
    load_local_env()
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--mode', choices=['demo', 'live'], default='live')
    args = parser.parse_args()
    MODE = args.mode
    TOKEN = os.environ.get('NEXUS_INGEST_TOKEN', '')
    DB = ROOT / ('nexusai-' + MODE + '.db')
    if TOKEN and len(TOKEN) < 24:
        parser.error('NEXUS_INGEST_TOKEN must have at least 24 characters')
    init()
    from feeds import FeedManager
    FEEDS = FeedManager(connect, LOCK)
    FEEDS.start()
    if MODE == 'demo':
        threading.Thread(target=generator, daemon=True).start()
    print(f'NexusAI: http://127.0.0.1:{args.port} | {MODE} mode', flush=True)
    ThreadingHTTPServer(('127.0.0.1', args.port), Handler).serve_forever()
