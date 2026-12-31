import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
import server

class OperationsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        server.DB = Path(self.tmp.name) / 'test.db'
        server.MODE = 'live'
        server.TOKEN = 'test-secret-with-at-least-24-characters'
        server.init(seed=True)
    def tearDown(self):
        self.tmp.cleanup()
    def event(self, eid='event-1', quantity=2):
        return server.ingest({'id':eid, 'sku':'SKU-101', 'quantity':quantity}, 'external')
    def test_duplicate_does_not_double_count(self):
        self.event()
        self.assertTrue(self.event()['duplicate'])
        s=server.snapshot()
        self.assertEqual(s['totals']['transactions'], 1)
        self.assertEqual(s['totals']['revenue'], 158)
        self.assertEqual(s['products'][0]['stock'], 178)
        with self.assertRaises(ValueError): self.event(quantity=3)
    def test_invalid_and_oversell_leave_inventory_unchanged(self):
        for qty in (-1, 0, True, 1.2, 181, 1001):
            with self.assertRaises(ValueError): self.event(quantity=qty)
        self.assertEqual(server.snapshot()['totals']['transactions'], 0)
        self.assertEqual(server.snapshot()['products'][0]['stock'], 180)
    def test_recommendation_approval_is_audited_without_order_or_stock_change(self):
        self.event(quantity=130)
        s=server.snapshot()
        self.assertEqual(len(s['decisions']), 1)
        did=s['decisions'][0]['id']
        server.decide(did, 'review')
        server.decide(did, 'approve')
        server.decide(did, 'approve')
        s=server.snapshot()
        self.assertEqual(len(s['audit']), 2)
        self.assertEqual(s['products'][0]['stock'], 50)
        self.assertEqual(s['decisions'][0]['status'], 'approved')
        with self.assertRaises(ValueError): server.decide(did, 'reject')
    def test_anomaly_detection(self):
        for i in range(10): self.event(str(i), 1)
        self.event('spike', 20)
        self.assertTrue(any(a['kind']=='Unusual quantity' for a in server.snapshot()['alerts']))
    def test_concurrent_duplicates_are_atomic(self):
        threads=[threading.Thread(target=self.event) for _ in range(8)]
        for t in threads: t.start()
        for t in threads: t.join()
        self.assertEqual(server.snapshot()['totals']['transactions'],1)
    def test_data_survives_reinitialization(self):
        self.event()
        server.init(seed=True)
        self.assertEqual(server.snapshot()['totals']['transactions'],1)
    def test_http_ingestion_auth_stream_and_static_assets(self):
        http=server.ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
        threading.Thread(target=http.serve_forever,daemon=True).start()
        base=f'http://127.0.0.1:{http.server_port}'
        try:
            body=json.dumps({'id':'http-1','sku':'SKU-101','quantity':2}).encode()
            req=urllib.request.Request(base+'/api/events',data=body,headers={'Content-Type':'application/json'})
            with self.assertRaises(urllib.error.HTTPError) as err: urllib.request.urlopen(req)
            self.assertEqual(err.exception.code,401)
            err.exception.close()
            req.add_header('Authorization','Bearer '+server.TOKEN)
            with urllib.request.urlopen(req) as r: self.assertFalse(json.load(r)['duplicate'])
            for path in ('/', '/app.js', '/style.css'):
                with urllib.request.urlopen(base+path) as r: self.assertEqual(r.status,200)
            with urllib.request.urlopen(base+'/api/stream',timeout=5) as r:
                s=json.loads(r.readline().decode().removeprefix('data: '))
                self.assertEqual(s['totals']['transactions'],1)
            req=urllib.request.Request(base+'/api/decisions',data=b'{}',headers={'Origin':'https://untrusted.example'})
            with self.assertRaises(urllib.error.HTTPError) as err: urllib.request.urlopen(req)
            self.assertEqual(err.exception.code,403)
            err.exception.close()
        finally:
            http.shutdown()
            http.server_close()

if __name__=='__main__': unittest.main()
