import json
import tempfile
import unittest
from pathlib import Path
import core

HEADER = 'transaction_id,transaction_date,ifsc,currency,amount\n'

class PipelineTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name)/'test.db'
        core.initialize(self.db)
    def tearDown(self):
        self.temp.cleanup()
    def ingest(self, rows):
        return core.ingest(self.db,'sample.csv',(HEADER+rows).encode())
    def test_ingest_and_duplicate_file(self):
        text='A1,2026-12-01,DEMO0000001,INR,10.00\nA2,2026-12-01,DEMO0000001,USDD,20\n'
        result=self.ingest(text)
        self.assertEqual((result['accepted'],result['pending']),(1,1))
        self.assertTrue(self.ingest(text)['duplicate'])
        self.assertEqual(core.analytics(self.db)['total'],2)
    def test_correction_requires_review(self):
        self.ingest('A1,2026-12-01,TESX0000123,EURO,20\n')
        r=core.records(self.db)[0]
        self.assertEqual(r['suggestions']['ifsc'][0]['value'],'TEST0000123')
        self.assertEqual(r['suggestions']['currency'][0]['value'],'EUR')
        with core.connect(self.db) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM transactions').fetchone()[0],0)
        corrected=dict(r['current'],ifsc='TEST0000123',currency='EUR')
        self.assertEqual(core.resolve(self.db,r['id'],corrected,r['version'])['status'],'resolved')
        with core.connect(self.db) as db:
            self.assertEqual(db.execute('SELECT currency FROM transactions').fetchone()[0],'EUR')
        self.assertEqual(len(core.audit_log(self.db,r['id'])),1)
        self.assertEqual(core.analytics(self.db)['causes'],{'ifsc':1,'currency':1})
        with self.assertRaises(RuntimeError):core.resolve(self.db,r['id'],corrected,r['version'])
    def test_failed_resubmission_and_duplicate_transaction(self):
        self.ingest('A1,2026-12-01,DEMO0000001,INR,10\nA1,2026-12-01,DEMO0000001,INR,10\n')
        r=core.records(self.db)[0]
        self.assertEqual(core.resolve(self.db,r['id'],r['current'],0)['status'],'pending')
        self.assertEqual(core.audit_log(self.db,r['id'])[0]['action'],'resubmit_failed')
        with self.assertRaises(RuntimeError):core.resolve(self.db,r['id'],r['current'],0)
    def test_invalid_amount_date_and_header(self):
        self.ingest('A1,2026-13-01,DEMO0000001,INR,NaN\n')
        self.assertEqual(set(core.records(self.db)[0]['errors']),{'transaction_date','amount'})
        with self.assertRaises(ValueError):core.ingest(self.db,'bad.csv',b'bad,header\n1,2')
    def test_wrong_column_count(self):
        self.ingest('A1,2026-12-01,DEMO0000001,INR,10,extra\n')
        self.assertIn('_row',core.records(self.db)[0]['errors'])

if __name__=='__main__':unittest.main()
