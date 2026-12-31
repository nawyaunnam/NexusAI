import io
import json
import os
import tempfile
import unittest
import urllib.error
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
import copilot
import feeds
import retail_import
import server

class FeedTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        server.DB=Path(self.temp.name)/'test.db'
        server.MODE='live'
        server.FEEDS=None
        server.init()
        self.manager=feeds.FeedManager(server.connect,server.LOCK)
    def tearDown(self): self.temp.cleanup()
    def test_live_database_has_no_simulated_catalog_or_events(self):
        s=server.snapshot()
        self.assertEqual(s['products'],[])
        self.assertEqual(s['events'],[])
    def test_failed_refresh_preserves_original_payload_and_success_time(self):
        payload={'source_date':'2026-01-01','value':7}
        with patch.dict(feeds.FETCHERS,{'fred':lambda:payload}): self.manager.refresh('fred')
        first=next(s for s in self.manager.snapshots() if s['id']=='fred')
        def fail(): raise urllib.error.URLError('offline')
        with patch.dict(feeds.FETCHERS,{'fred':fail}): self.manager.refresh('fred')
        last=next(s for s in self.manager.snapshots() if s['id']=='fred')
        self.assertEqual(last['data'],payload)
        self.assertEqual(last['last_success'],first['last_success'])
        self.assertEqual(last['status'],'error')
        with server.connect() as db: db.execute('UPDATE feeds SET success=0.1 WHERE id=?',('fred',))
        self.assertTrue(next(s for s in self.manager.snapshots() if s['id']=='fred')['stale'])
    def test_missing_credentials_do_not_call_external_services(self):
        with patch.dict(os.environ,{},clear=True),patch('feeds.get_json') as request:
            for fn in (feeds.census,feeds.sec):
                with self.assertRaises(feeds.SetupRequired): fn()
            request.assert_not_called()
    def test_missing_weather_measure_is_not_a_zero(self):
        raw={'current':{'temperature_2m':None}}
        with patch('feeds.get_json',return_value=raw):
            with self.assertRaises(ValueError): feeds.weather()
    def test_retail_returns_and_segments_keep_historical_semantics(self):
        rows=[('InvoiceNo','StockCode','Description','Quantity','InvoiceDate','UnitPrice','CustomerID','Country'),('1','A','Item',2,datetime(2011,1,1),10,100,'UK'),('2','A','Item',3,datetime(2011,1,2),10,100,'UK'),('C3','A','Item',-1,datetime(2011,1,3),10,100,'UK')]
        class Sheet:
            def iter_rows(self,values_only=True): return iter(rows)
        class Book:
            active=Sheet()
            def close(self): pass
        with patch('retail_import.load_workbook',return_value=Book()): result=retail_import.summarize_workbook('unused')
        self.assertEqual(result['net_sales_gbp'],40)
        self.assertEqual(result['positive_sales_gbp'],50)
        self.assertEqual(result['cancellation_rows'],1)
        self.assertEqual(result['segments']['Recent repeat buyers'],1)
    def test_gemini_billing_error_is_clear_without_exposing_key(self):
        error=urllib.error.HTTPError('https://generativelanguage.googleapis.com',403,'Forbidden',{},io.BytesIO(b'{"error":{"message":"Free tier unavailable, set up billing"}}'))
        with patch.dict(os.environ,{'GEMINI_API_KEY':'private-test-key'}),patch('copilot.urllib.request.urlopen',side_effect=error):
            with self.assertRaisesRegex(ValueError,'requires billing') as caught: copilot.generate('Summarize',server.snapshot())
        self.assertNotIn('private-test-key',str(caught.exception))
    def test_gemini_sends_only_curated_evidence(self):
        captured={}
        class Response(io.BytesIO): pass
        def response(request,**kwargs):
            captured['payload']=json.loads(request.data)
            return Response(b'{"candidates":[{"content":{"parts":[{"text":"Answer"}]}}]}')
        s=server.snapshot();s['audit']=[{'private':'not-for-model'}];s['events']=[{'customer':'not-for-model'}]
        with patch.dict(os.environ,{'GEMINI_API_KEY':'private-test-key'}),patch('copilot.urllib.request.urlopen',side_effect=response):
            result=copilot.generate('Summarize',s)
        self.assertEqual(result['answer'],'Answer')
        serialized=json.dumps(captured['payload'])
        self.assertNotIn('private-test-key',serialized)
        self.assertNotIn('not-for-model',serialized)

if __name__=='__main__': unittest.main()
