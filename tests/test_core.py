import json
import unittest
from pathlib import Path
import core

HEADER = 'transaction_id,transaction_date,ifsc,currency,amount\n'

class PipelineTest(unittest.TestCase):
    def setUp(self):
        self.db = Path('.test-tmp')/('test-' + self._testMethodName + '.db')
        self.db.parent.mkdir(exist_ok=True)
        for suffix in ('', '-wal', '-shm'):
            self.db.with_name(self.db.name + suffix).unlink(missing_ok=True)
        core.initialize(self.db)
    def tearDown(self):
        for suffix in ('', '-wal', '-shm'):
            self.db.with_name(self.db.name + suffix).unlink(missing_ok=True)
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
        self.assertEqual(core.resolve(self.db,r['id'],corrected,r['version'],'alice')['status'],'pending')
        self.assertEqual(core.approve(self.db,r['id'],r['version'] + 1,'bob')['status'],'resolved')
        with core.connect(self.db) as db:
            self.assertEqual(db.execute('SELECT currency FROM transactions').fetchone()[0],'EUR')
        self.assertEqual(len(core.audit_log(self.db,r['id'])),2)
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
    def test_possible_duplicate_can_be_dismissed(self):
        self.ingest('A1,2026-12-01,DEMO0000001,INR,10\nA2,2026-12-01,DEMO0000001,INR,10\n')
        record=core.records(self.db)[0]
        self.assertIn('_possible_duplicate',record['errors'])
        proposal=core.resolve(self.db,record['id'],record['current'],record['version'],'reviewer')
        self.assertEqual(core.dismiss(self.db,record['id'],proposal['version'],'approver')['status'],'dismissed')
        self.assertEqual(core.audit_log(self.db,record['id'])[0]['action'],'dismissed')
    def test_pagination(self):
        self.ingest('A1,2026-12-01,DEMO0000001,INR,10\nA2,2026-12-01,DEMO0000002,USD,20\n')
        self.assertEqual(len(core.records(self.db,'all',1,0)),1)
        self.assertEqual(len(core.records(self.db,'all',1,1)),1)

if __name__=='__main__':unittest.main()
