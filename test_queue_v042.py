"""Isolated queue regression tests; never touches the real workspace."""
from contextlib import closing
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
import urllib.error

HERE=Path(__file__).resolve().parent
STUB=r"""
import argparse,json,subprocess,sys,time
from pathlib import Path
p=argparse.ArgumentParser()
p.add_argument('--queue-run-id',required=True)
p.add_argument('--kind',default='completed')
a=p.parse_args()
folder=Path('workspace/pipeline_runs')/a.queue_run_id
folder.mkdir(parents=True)
manifest=folder/'pipeline_manifest.json'
data={'status':'running','video':'test.mp4','stages':[{'status':'running'}],'final_manifests':[]}
def save(): manifest.write_text(json.dumps(data),encoding='utf-8')
save()
if a.kind=='long':
    child=subprocess.Popen([sys.executable,'-u','-c',"import time; from pathlib import Path; p=Path('heartbeat');\nwhile True:\n p.write_text(str(time.time())); time.sleep(.1)"])
    print('child started',flush=True)
    child.wait()
else:
    data['status']=a.kind;data['stages'][0]['status']='ok';save()
    print('Pipeline:',manifest.resolve(),flush=True)
    sys.exit(1 if a.kind=='failed' else 0)
"""

class QueueTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        shutil.copyfile(HERE/'dashboard_v0_4_2.py',self.root/'dashboard_v0_4_2.py')
        (self.root/'pipeline_v1_2.py').write_text(STUB,encoding='utf-8')
        (self.root/'workspace').mkdir()
        spec=importlib.util.spec_from_file_location('test_dashboard',self.root/'dashboard_v0_4_2.py')
        self.d=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.d)
        self.worker=None;self.server=None
    def tearDown(self):
        if self.d.ACTIVE:
            try: self.d.queue_control('cancel',self.d.ACTIVE['id'])
            except (ValueError,OSError): pass
        if self.worker: self.worker.join(10)
        if self.server: self.server.shutdown();self.server.server_close()
        self.tmp.cleanup()
    def task(self,kind='completed'):
        return self.d.enqueue('test.mp4','preset',['--kind',kind])
    def rows(self):
        return {r['id']:r for r in self.d.queue_snapshot()[1]}
    def run_one(self):
        item=self.d.claim_task();self.assertIsNotNone(item)
        self.d.worker(item[1],item[0],item[2]);return item[0]
    def wait_for(self,predicate):
        for _ in range(150):
            if predicate(): return
            time.sleep(.05)
        self.fail('Tempo de espera excedido')
    def test_migration_preserves_old_rows_and_reviews(self):
        with closing(sqlite3.connect(self.d.WORK/'reviews.sqlite3')) as db, db:
            db.execute("CREATE TABLE production_queue (id INTEGER PRIMARY KEY AUTOINCREMENT,video TEXT NOT NULL,preset TEXT NOT NULL,args TEXT NOT NULL,status TEXT NOT NULL,created TEXT NOT NULL,log TEXT NOT NULL DEFAULT '')")
            db.execute("INSERT INTO production_queue VALUES (1,'old.mp4','old','[]','completed','old','old log')")
            db.execute('CREATE TABLE reviews (id TEXT PRIMARY KEY,decision TEXT NOT NULL)')
            db.execute("INSERT INTO reviews VALUES ('keep','Aprovado')")
        self.assertEqual(self.rows()[1]['status'],'completed')
        with self.d.queue_db() as db:
            self.assertEqual(db.execute("SELECT decision FROM reviews").fetchone()[0],'Aprovado')
            self.assertEqual(db.execute("SELECT log FROM production_queue").fetchone()[0],'old log')
    def test_database_connections_closed_and_rollback(self):
        with self.d.queue_db() as db:
            db.execute("INSERT INTO queue_settings VALUES ('probe','committed')")
        with self.assertRaises(sqlite3.ProgrammingError):
            db.execute('SELECT 1')
        with self.assertRaises(RuntimeError):
            with self.d.database() as failed:
                failed.execute("UPDATE queue_settings SET value='bad' WHERE key='probe'")
                raise RuntimeError('rollback')
        with self.assertRaises(sqlite3.ProgrammingError):
            failed.execute('SELECT 1')
        with self.d.database() as check:
            self.assertEqual(check.execute("SELECT value FROM queue_settings WHERE key='probe'").fetchone()[0],'committed')
        with self.assertRaises(sqlite3.ProgrammingError):
            check.execute('SELECT 1')
        # Keep references to closed connections while deleting the DB.
        # Windows denies deletion if a connection still holds the file.
        (self.d.WORK/'reviews.sqlite3').unlink()
        self.assertFalse((self.d.WORK/'reviews.sqlite3').exists())

    def test_pause_priority_cancel_retry(self):
        a,b,c=self.task(),self.task(),self.task()
        self.d.queue_control('pause')
        self.assertTrue(self.d.queue_snapshot()[2])
        self.assertIsNone(self.d.claim_task())
        self.d.queue_control('prioritize',c)
        self.d.queue_control('cancel',b)
        self.d.queue_control('resume')
        self.assertEqual(self.run_one(),c)
        self.assertEqual(self.run_one(),a)
        self.assertEqual(self.rows()[b]['status'],'cancelled')
        self.d.queue_control('retry',b)
        rows=self.rows();retry=max(rows)
        self.assertEqual(rows[retry]['retry_of'],b)
        self.assertEqual(self.run_one(),retry)
        self.assertEqual(self.rows()[b]['status'],'cancelled')
        with self.assertRaises(ValueError): self.d.queue_control('cancel',retry)
    def test_cancel_before_spawn_and_recover(self):
        a=self.task();item=self.d.claim_task()
        self.d.queue_control('cancel',a)
        self.d.worker(item[1],a,item[2])
        self.assertEqual(self.rows()[a]['status'],'cancelled')
        b=self.task();self.d.claim_task()
        self.d.recover_queue()
        self.assertEqual(self.rows()[b]['status'],'interrupted')
        self.d.ACTIVE=None
    def test_cancel_tree_preserves_output_and_pauses_next(self):
        a,b=self.task('long'),self.task()
        old=self.root/'workspace'/'old.mp4';old.write_bytes(b'keep')
        item=self.d.claim_task()
        self.worker=threading.Thread(target=self.d.worker,args=(item[1],a,item[2]))
        self.worker.start()
        heartbeat=self.root/'heartbeat'
        self.wait_for(heartbeat.exists)
        self.d.queue_control('pause')
        self.assertEqual(self.rows()[a]['status'],'running')
        self.d.queue_control('cancel',a)
        self.worker.join(10);self.assertFalse(self.worker.is_alive())
        old_heartbeat=heartbeat.read_text()
        time.sleep(.5);self.assertEqual(heartbeat.read_text(),old_heartbeat)
        self.assertEqual(old.read_bytes(),b'keep')
        self.assertEqual(self.rows()[a]['status'],'cancelled')
        self.assertEqual(self.rows()[b]['status'],'queued')
        report=json.loads(self.d.report_path(item[2]).read_text())
        self.assertEqual(report['status'],'cancelled')
        self.assertEqual(report['stages'][0]['status'],'cancelled')
        self.assertIsNone(self.d.claim_task())
        self.d.queue_control('resume');self.assertEqual(self.run_one(),b)
    def test_no_clips_and_failed_retry(self):
        a=self.task('no_clips');b=self.task('failed')
        self.run_one();self.run_one()
        self.assertEqual(self.rows()[a]['status'],'no_clips')
        self.assertEqual(self.rows()[b]['status'],'failed')
        self.d.queue_control('retry',b)
        self.assertEqual(self.rows()[max(self.rows())]['retry_of'],b)
    def test_http_routes_and_token(self):
        self.server=self.d.ThreadingHTTPServer(('127.0.0.1',0),self.d.Handler)
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        base='http://127.0.0.1:'+str(self.server.server_port)
        def post(data,token=True):
            req=urllib.request.Request(base+'/queue-action',data=data.encode(),headers={'X-Token':self.d.TOKEN if token else 'bad'})
            return urllib.request.urlopen(req)
        with self.assertRaises(urllib.error.HTTPError) as err: post('action=pause',False)
        try: self.assertEqual(err.exception.code,403)
        finally: err.exception.close()
        a=self.task()
        with post('action=pause') as r: self.assertEqual(r.status,200)
        with post(f'action=cancel&id={a}') as r: self.assertEqual(r.status,200)
        with urllib.request.urlopen(base+'/state') as r: state=json.load(r)
        self.assertTrue(state['queue_paused']);self.assertEqual(state['queue'][0]['status'],'cancelled')
        with urllib.request.urlopen(base+f'/queue-log?id={a}') as r: self.assertIn('Cancelada',json.load(r)['log'])

if __name__=='__main__':unittest.main(verbosity=2)
