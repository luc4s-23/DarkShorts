"""Isolated queue/export regression tests; never touches the real workspace."""
from contextlib import closing
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import urllib.request
import urllib.error

HERE=Path(__file__).resolve().parents[1]
PACKAGE=HERE/'darkshorts_studio'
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
        shutil.copytree(PACKAGE,self.root/'darkshorts_studio',ignore=shutil.ignore_patterns('__pycache__'))
        (self.root/'darkshorts_studio'/'pipeline.py').write_text(STUB,encoding='utf-8')
        (self.root/'workspace').mkdir()
        spec=importlib.util.spec_from_file_location('darkshorts_studio.test_dashboard',self.root/'darkshorts_studio'/'dashboard.py')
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

class ExportTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        shutil.copytree(PACKAGE,self.root/'darkshorts_studio',ignore=shutil.ignore_patterns('__pycache__'))
        spec=importlib.util.spec_from_file_location('darkshorts_studio.export_dashboard',self.root/'darkshorts_studio'/'dashboard.py')
        self.d=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.d)
        self.d.WORK.mkdir()
        self.server=None
        self.a=self.fixture('one','Aprovado')
        self.b=self.fixture('two','Pendente')
        self.c=self.fixture('three','Rejeitado')
    def tearDown(self):
        if self.server:
            self.server.shutdown();self.server.server_close()
        self.tmp.cleanup()
    def fixture(self,name,decision,with_plan=True):
        folder=self.d.WORK/'analysis'/name;folder.mkdir(parents=True)
        mp4=folder/'video.mp4';mp4.write_bytes((name+' MP4 fixture').encode())
        plan=folder/'creative_manifest.json'
        if with_plan:
            self.d.write_json(plan,{'plans':[{'clip_id':'clip_001','title':'Ação: '+name+' / ?','description':'Descrição '+name,'hashtags':['#Fortnite','#Shorts'],'hook':'Veja!'}]})
        final=folder/'final_manifest.json';self.d.write_json(final,{'creative':str(plan),'videos':[{'file':mp4.name,'title':'fallback '+name,'clip_id':'clip_001','status':'rendered'}]})
        run=self.d.WORK/'pipeline_runs'/name;run.mkdir(parents=True);self.d.write_json(run/'pipeline_manifest.json',{'video':name,'status':'completed','final_manifests':[str(final)]})
        row=next(r for r in self.d.gallery_rows() if r['run']==name)
        with self.d.database() as db: db.execute('INSERT INTO reviews VALUES (?,?)',(row['id'],decision))
        return row['id']
    def get_rows(self):return {r['id']:r for r in self.d.gallery_with_exports()}
    def approve(self,key):
        with self.d.LOCK,self.d.database() as db: db.execute("UPDATE reviews SET decision='Aprovado' WHERE id=?",(key,))
    def test_batch_copy_and_metadata(self):
        self.approve(self.b)
        before=self.get_rows(); originals={k:Path(before[k]['path']).read_bytes() for k in (self.a,self.b)}
        manifest=self.d.export_batch([self.a,self.b])
        folder=self.d.WORK/'exports'/manifest['package']
        for k,item in zip((self.a,self.b),manifest['items']):
            self.assertEqual(item['video_id'],k)
            self.assertEqual((folder/item['video_file']).read_bytes(),originals[k])
            self.assertEqual(Path(before[k]['path']).read_bytes(),originals[k])
            txt=(folder/item['text_file']).read_text(encoding='utf-8-sig')
            self.assertIn('#Fortnite #Shorts',txt);self.assertIn('Descrição',txt);self.assertIn('Ação:',txt)
            self.assertTrue(self.get_rows()[k]['exported'])
        self.assertFalse(self.get_rows()[self.c]['exported'])
        self.assertEqual(self.d.read_json(folder/'export_manifest.json'),manifest)
    def test_reject_unapproved_duplicate_and_invalid(self):
        for invalid in ([self.a,self.b],[self.c],['../bad'],[],['f'*64]):
            with self.assertRaises(ValueError): self.d.export_batch(invalid)
        self.assertEqual(self.d.export_history(),[])
        self.d.export_batch([self.a,self.a])
        with self.assertRaises(ValueError):self.d.export_batch([self.a])
        self.assertEqual(len(self.d.export_history()),1)
        self.assertEqual(self.d.export_history()[0]['count'],1)
    def test_missing_copy_allows_new_export_without_overwrite(self):
        pkg=self.d.export_batch([self.a]);item=pkg['items'][0]
        old=self.d.WORK/'exports'/pkg['package']
        (old/item['video_file']).unlink()
        self.assertFalse(self.get_rows()[self.a]['exported'])
        new=self.d.export_batch([self.a])
        self.assertNotEqual(new['package'],pkg['package'])
        self.assertTrue((old/'export_manifest.json').exists())
        self.assertTrue(self.get_rows()[self.a]['exported'])
        self.assertEqual(len(self.d.export_history()),2)
    def test_failed_copy_or_revoked_approval_no_partial_package(self):
        with patch.object(self.d.shutil,'copy2',side_effect=OSError('test failure')):
            with self.assertRaises(OSError): self.d.export_batch([self.a])
        self.assertEqual(list((self.d.WORK/'exports').iterdir()),[])
        original=self.d.shutil.copy2
        def revoke(*args):
            result=original(*args)
            with self.d.database() as db:db.execute("UPDATE reviews SET decision='Rejeitado' WHERE id=?",(self.a,))
            return result
        with patch.object(self.d.shutil,'copy2',side_effect=revoke):
            with self.assertRaises(ValueError):self.d.export_batch([self.a])
        self.assertEqual(list((self.d.WORK/'exports').iterdir()),[])
        self.approve(self.a);self.d.export_batch([self.a])
    def test_publication_independent_and_persistent(self):
        self.d.export_batch([self.a])
        self.d.set_publication(self.a,'YouTube',True)
        self.d.set_publication(self.a,'TikTok',True)
        first=self.d.publication_rows()[self.a]['YouTube']
        self.d.set_publication(self.a,'YouTube',True)
        self.assertEqual(self.d.publication_rows()[self.a]['YouTube'],first)
        # Import a fresh module instance to simulate restart.
        spec=importlib.util.spec_from_file_location('darkshorts_studio.export_dashboard_again',self.root/'darkshorts_studio'/'dashboard.py')
        other=importlib.util.module_from_spec(spec);spec.loader.exec_module(other)
        self.assertEqual(set(other.publication_rows()[self.a]),{'YouTube','TikTok'})
        other.set_publication(self.a,'YouTube',False)
        self.assertEqual(set(other.publication_rows()[self.a]),{'TikTok'})
        with self.assertRaises(ValueError):other.set_publication(self.b,'YouTube',True)
        with self.assertRaises(ValueError):other.set_publication(self.a,'INVALID',True)
    def test_fallback_title_and_no_made_up_tags(self):
        key=self.fixture('old','Aprovado',False)
        pkg=self.d.export_batch([key])
        self.assertEqual(pkg['items'][0]['title'],'fallback old')
        self.assertEqual(pkg['items'][0]['hashtags'],[])
    def test_download_routes_token_and_path_safety(self):
        self.server=self.d.ThreadingHTTPServer(('127.0.0.1',0),self.d.Handler)
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        base='http://127.0.0.1:'+str(self.server.server_port)
        def post(path,data,token=True):
            req=urllib.request.Request(base+path,data=json.dumps(data).encode(),headers={'X-Token':self.d.TOKEN if token else 'wrong','Content-Type':'application/json'})
            return urllib.request.urlopen(req)
        def expect_error(fn,code):
            with self.assertRaises(urllib.error.HTTPError) as err:fn()
            try:self.assertEqual(err.exception.code,code)
            finally:err.exception.close()
        expect_error(lambda:post('/export',{'ids':[self.a]},False),403)
        expect_error(lambda:post('/export',{'ids':[self.b]}),409)
        with post('/export',{'ids':[self.a]}) as r: pkg=json.load(r)['package']
        with urllib.request.urlopen(base+'/exports') as r:
            rows=json.load(r);self.assertEqual(rows['packages'][0]['package'],pkg)
        with urllib.request.urlopen(base+'/export-download?package='+pkg+'&id='+self.a+'&kind=video') as r:
            self.assertIn('attachment',r.headers['Content-Disposition'])
            self.assertEqual(r.read(),Path(self.get_rows()[self.a]['path']).read_bytes())
        expect_error(lambda:urllib.request.urlopen(base+'/export-download?package=..&kind=manifest'),404)
        expect_error(lambda:urllib.request.urlopen(base+'/export-download?package='+pkg+'&id='+self.b+'&kind=video'),404)
        with post('/publication',{'id':self.a,'platform':'Instagram','published':True}) as r:self.assertEqual(r.status,200)
        self.assertIn('Instagram',self.get_rows()[self.a]['publications'])
        manifest=self.d.WORK/'exports'/pkg/'export_manifest.json'
        data=self.d.read_json(manifest);data['items'][0]['video_file']='../outside.mp4';self.d.write_json(manifest,data)
        expect_error(lambda:urllib.request.urlopen(base+'/export-download?package='+pkg+'&id='+self.a+'&kind=video'),404)

    def test_v14_publication_draft_persists_and_flows_to_export(self):
        defaults=self.d.get_publication_text(self.a)
        self.assertFalse(defaults['custom']);self.assertEqual(defaults['title'],'Ação: one / ?')
        original=Path(self.get_rows()[self.a]['path']).read_bytes()
        creative=Path(self.get_rows()[self.a]['manifest']).parent/'creative_manifest.json'
        creative_bytes=creative.read_bytes()
        self.d.save_publication_text(self.a,{'title':'Novo título','description':'Descrição personalizada','hashtags':'Fortnite #shorts #FORTNITE'})
        spec=importlib.util.spec_from_file_location('darkshorts_studio.publication_restart',self.root/'darkshorts_studio'/'dashboard.py')
        other=importlib.util.module_from_spec(spec);spec.loader.exec_module(other)
        draft=other.get_publication_text(self.a)
        self.assertTrue(draft['custom']);self.assertEqual(draft['hashtags'],['#Fortnite','#shorts'])
        self.assertTrue(self.get_rows()[self.a]['publication_draft'])
        pkg=other.export_batch([self.a]);item=pkg['items'][0]
        self.assertEqual(item['title'],'Novo título');self.assertEqual(item['description'],'Descrição personalizada')
        self.assertEqual(item['hook'],'Veja!');self.assertEqual(item['hashtags'],['#Fortnite','#shorts'])
        folder=self.d.WORK/'exports'/pkg['package']
        self.assertIn('Descrição personalizada',(folder/item['text_file']).read_text(encoding='utf-8-sig'))
        self.assertEqual((folder/item['video_file']).read_bytes(),original)
        self.assertEqual(creative.read_bytes(),creative_bytes)
        self.assertTrue(other.get_publication_text(self.a)['locked'])

    def test_v14_reset_and_empty_optional_fields(self):
        self.d.save_publication_text(self.a,{'title':'Só título','description':'','hashtags':''})
        self.assertEqual(self.d.get_publication_text(self.a)['hashtags'],[])
        self.d.save_publication_text(self.a,{},reset=True)
        self.assertFalse(self.d.get_publication_text(self.a)['custom'])
        self.assertEqual(self.d.get_publication_text(self.a)['description'],'Descrição one')

    def test_v14_invalid_publication_fields_and_export_lock(self):
        good={'title':'Título','description':'Descrição','hashtags':'#Fortnite'}
        self.d.save_publication_text(self.a,good)
        for bad in [
            {'title':''},{'title':'x'*121},{'title':'line\nbreak'},{'description':'x'*2001},
            {'description':None},{'hashtags':'#bad-tag'},{'hashtags':'#'},{'hashtags':'#'+'x'*65},
            {'hashtags':' '.join('tag'+str(i) for i in range(26))}
        ]:
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                self.d.save_publication_text(self.a,{**good,**bad})
        self.assertEqual(self.d.get_publication_text(self.a)['title'],'Título')
        with self.assertRaises(ValueError):self.d.save_publication_text('f'*64,good)
        self.d.EXPORT_LOCK.acquire()
        try:
            with self.assertRaises(ValueError):self.d.save_publication_text(self.a,good)
        finally:self.d.EXPORT_LOCK.release()

    def test_v14_exported_text_is_immutable(self):
        self.d.save_publication_text(self.a,{'title':'Antes','description':'','hashtags':''})
        pkg=self.d.export_batch([self.a]);folder=self.d.WORK/'exports'/pkg['package']
        original={p.name:p.read_bytes() for p in folder.iterdir()}
        with self.assertRaises(ValueError):self.d.save_publication_text(self.a,{'title':'Depois','description':'','hashtags':''})
        with self.assertRaises(ValueError):self.d.save_publication_text(self.a,{},reset=True)
        self.assertEqual({p.name:p.read_bytes() for p in folder.iterdir()},original)

    def test_v14_zip_stream_all_files_without_permanent_archive(self):
        import io,zipfile
        self.approve(self.b)
        exported=self.d.export_batch([self.a,self.b]);pkg=exported['package']
        folder=self.d.WORK/'exports'/pkg
        expected={p.name:p.read_bytes() for p in folder.iterdir()}
        self.server=self.d.ThreadingHTTPServer(('127.0.0.1',0),self.d.Handler)
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        base='http://127.0.0.1:'+str(self.server.server_port)
        with urllib.request.urlopen(base+'/export-zip?package='+pkg) as r:
            self.assertEqual(r.status,200);self.assertEqual(r.headers['Content-Type'],'application/zip')
            self.assertIn(pkg+'.zip',r.headers['Content-Disposition'])
            data=r.read()
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual({n:z.read(n) for n in z.namelist()},expected)
            self.assertTrue(all(i.compress_type==zipfile.ZIP_STORED for i in z.infolist()))
        self.assertEqual({p.name:p.read_bytes() for p in folder.iterdir()},expected)
        self.assertEqual(list((self.d.WORK/'exports').glob('*.zip')),[])
        self.assertEqual(self.d.publication_rows(),{})

    def test_v14_zip_legacy_export_manifest(self):
        import io,zipfile
        pkg=self.d.export_batch([self.a]);folder=self.d.WORK/'exports'/pkg['package']
        pkg['version']='0.5';self.d.write_json(folder/'export_manifest.json',pkg)
        stream=io.BytesIO()
        self.d.write_export_zip(stream,self.d.export_zip_files(pkg['package']))
        with zipfile.ZipFile(stream) as z:
            self.assertEqual(json.loads(z.read('export_manifest.json'))['version'],'0.5')
            self.assertEqual(z.read(pkg['items'][0]['video_file']),(folder/pkg['items'][0]['video_file']).read_bytes())

    def test_v14_zip_refuses_incomplete_or_unsafe_manifest(self):
        pkg=self.d.export_batch([self.a]);folder=self.d.WORK/'exports'/pkg['package']
        item=pkg['items'][0];txt=folder/item['text_file'];original=txt.read_bytes();txt.unlink()
        with self.assertRaises(ValueError):self.d.export_zip_files(pkg['package'])
        txt.write_bytes(original)
        for bad in ['../private.mp4','video:bad.mp4',item['text_file']]:
            manifest=self.d.read_json(folder/'export_manifest.json')
            manifest['items'][0]['video_file']=bad;self.d.write_json(folder/'export_manifest.json',manifest)
            with self.assertRaises(ValueError):self.d.export_zip_files(pkg['package'])
        self.d.write_json(folder/'export_manifest.json',pkg)
        video=folder/item['video_file'];video.write_bytes(b'truncated')
        with self.assertRaises(ValueError):self.d.export_zip_files(pkg['package'])

    def test_v14_http_publication_and_zip_errors(self):
        self.server=self.d.ThreadingHTTPServer(('127.0.0.1',0),self.d.Handler)
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        base='http://127.0.0.1:'+str(self.server.server_port)
        def post(data,token=True):
            req=urllib.request.Request(base+'/publication-text',data=json.dumps(data).encode(),headers={'X-Token':self.d.TOKEN if token else 'wrong','Content-Type':'application/json'})
            return urllib.request.urlopen(req)
        def error(fn,code):
            with self.assertRaises(urllib.error.HTTPError) as ex: fn()
            self.assertEqual(ex.exception.code,code);ex.exception.close()
        data={'id':self.a,'title':'Título','description':'Ação','hashtags':'#Fortnite'}
        error(lambda:post(data,False),403)
        with post(data) as r:self.assertEqual(r.status,200)
        with urllib.request.urlopen(base+'/publication-text?id='+self.a) as r:self.assertEqual(json.load(r)['title'],'Título')
        error(lambda:post({**data,'reset':'yes'}),409)
        error(lambda:urllib.request.urlopen(base+'/publication-text?id=..'),404)
        pkg=self.d.export_batch([self.a]);folder=self.d.WORK/'exports'/pkg['package']
        error(lambda:post(data),409)
        error(lambda:urllib.request.urlopen(base+'/export-zip?package=..'),404)
        self.d.ZIP_LOCK.acquire()
        try:error(lambda:urllib.request.urlopen(base+'/export-zip?package='+pkg['package']),409)
        finally:self.d.ZIP_LOCK.release()
        (folder/pkg['items'][0]['text_file']).unlink()
        error(lambda:urllib.request.urlopen(base+'/export-zip?package='+pkg['package']),404)

class StorageTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        shutil.copytree(PACKAGE,self.root/'darkshorts_studio',ignore=shutil.ignore_patterns('__pycache__'))
        spec=importlib.util.spec_from_file_location('darkshorts_studio.storage_dashboard',self.root/'darkshorts_studio'/'dashboard.py')
        self.d=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.d)
        folder=self.d.WORK/'input'/'gameplays';folder.mkdir(parents=True)
        self.video=folder/'test.mp4';self.video.write_bytes(b'raw original')
        self.analysis=self.d.WORK/'analysis'/'test'/'run_old';self.analysis.mkdir(parents=True)
        self.frame=self.analysis/'frame_00001.jpg';self.frame.write_bytes(b'cache')
        self.sheet=self.analysis/'contact_sheet.jpg';self.sheet.write_bytes(b'cache2')
        self.other=self.analysis/'unrecognized.jpg';self.other.write_bytes(b'keep')
        self.am=self.analysis/'analysis_manifest.json';self.d.write_json(self.am,{'video':str(self.video),'frames':[self.frame.name],'candidates':[]})
        clips=self.analysis/'clips'/'run';clips.mkdir(parents=True)
        self.clip=clips/'source.mp4';self.clip.write_bytes(b'clip keep')
        edits=clips/'edicoes'/'run';edits.mkdir(parents=True)
        self.edit=edits/'vertical.mp4';self.edit.write_bytes(b'edit intermediate')
        self.em=edits/'edits_manifest.json';self.d.write_json(self.em,{'edits':[{'file':self.edit.name,'status':'rendered'}]})
        final=edits/'finalizados'/'run';final.mkdir(parents=True)
        self.final=final/'short.mp4';self.final.write_bytes(b'short keep')
        self.fm=final/'final_manifest.json';self.d.write_json(self.fm,{'edits':str(self.em),'videos':[{'file':self.final.name,'clip_id':'clip_001','status':'rendered','title':'Teste'}]})
        run=self.d.WORK/'pipeline_runs'/'run_old';run.mkdir(parents=True)
        self.report=run/'pipeline_manifest.json';self.d.write_json(self.report,{'video':str(self.video),'analysis_manifest':str(self.am),'status':'completed','final_manifests':[str(self.fm)]})
        self.key=self.d.gallery_rows()[0]['id']
    def tearDown(self):self.tmp.cleanup()
    def review(self,decision):
        with self.d.LOCK,self.d.database() as db:db.execute('INSERT OR REPLACE INTO reviews VALUES (?,?)',(self.key,decision))
    def state(self):return self.d.storage_snapshot()['projects'][0]
    def completed(self):
        self.review('Aprovado');return self.d.export_batch([self.key])
    def old_posted(self):
        self.d.set_publication(self.key,'YouTube',True)
        old=time.time()-12*86400;os.utime(self.report,(old,old))
        with self.d.database() as db:db.execute("UPDATE publications SET published_at='2020-01-01T00:00:00'")
    def test_archive_only_after_resolved_and_exported_restore_pin(self):
        self.assertFalse(self.state()['archived']);self.review('Aprovado');self.assertFalse(self.state()['archived'])
        self.d.export_batch([self.key]);self.assertTrue(self.state()['archived'])
        self.assertEqual(self.d.active_catalog(),[])
        self.assertTrue(self.video.is_file())
        self.d.change_archive(self.video.name,'restore')
        self.assertTrue(self.state()['pinned']);self.assertFalse(self.state()['archived'])
        self.assertEqual(len(self.d.active_catalog()),1)
        self.d.change_archive(self.video.name,'automatic');self.assertTrue(self.state()['archived'])
        self.review('Pendente');self.assertFalse(self.state()['archived'])
    def test_pending_task_blocks_archive_and_cleanup(self):
        self.completed();self.old_posted()
        self.d.enqueue(self.video.name,'',[])
        self.assertFalse(self.state()['archived'])
        self.assertFalse(self.state()['clean'])
        with self.assertRaises(ValueError):self.d.change_archive(self.video.name,'archive')
    def test_age_and_posting_gate_auto_disabled(self):
        self.completed()
        self.assertFalse(self.state()['clean'])
        self.d.set_publication(self.key,'YouTube',True)
        self.assertFalse(self.state()['clean'])
        self.old_posted()
        self.assertTrue(self.state()['clean'])
        self.assertEqual(self.d.cleanup_eligible(automatic=True)['files'],0)
        self.assertTrue(self.edit.exists())
    def test_safe_cleanup_preserves_finals_source_and_history(self):
        pkg=self.completed();self.old_posted()
        self.assertEqual(self.state()['cleanup_files'],3)
        self.d.set_auto_cleanup(True)
        result=self.d.cleanup_eligible(automatic=True)
        self.assertEqual(result['files'],3)
        for file in (self.frame,self.sheet,self.edit):self.assertFalse(file.exists())
        for file in (self.video,self.clip,self.final,self.am,self.em,self.fm,self.report,self.other):self.assertTrue(file.is_file())
        target=self.d.WORK/'exports'/pkg['package']/pkg['items'][0]['video_file']
        self.assertEqual(target.read_bytes(),self.final.read_bytes())
        self.assertEqual(self.state()['cleanup_files'],0)
        self.assertEqual(len(self.d.storage_snapshot()['history']),1)
        self.assertEqual(self.d.cleanup_eligible()['files'],0)
    def test_missing_or_changed_approval_blocks_cleanup(self):
        self.completed();self.old_posted()
        self.review('Pendente')
        self.assertEqual(self.d.cleanup_eligible()['files'],0)
        self.assertTrue(self.frame.exists());self.assertTrue(self.edit.exists())
    def test_revision_pending_blocks_until_reviewed(self):
        self.completed()
        revised=self.fm.parent/'revision.mp4';revised.write_bytes(b'revision')
        m=self.fm.parent/'rev_final.json';self.d.write_json(m,{'videos':[{'file':revised.name,'status':'rendered','clip_id':'clip_001'}]})
        run=self.d.WORK/'pipeline_runs'/'revision';run.mkdir()
        self.d.write_json(run/'pipeline_manifest.json',{'video':self.final.name,'parent_video':self.key,'status':'completed','final_manifests':[str(m)]})
        self.assertEqual(self.state()['shorts'],2);self.assertFalse(self.state()['archived'])
    def test_legacy_path_blocks_cleanup_but_archive_reversible(self):
        self.completed();self.old_posted()
        d=self.d.read_json(self.report);d['video']=str(self.root/'old'/'test.mp4');self.d.write_json(self.report,d)
        self.old_posted()
        self.assertTrue(self.state()['archived']);self.assertFalse(self.state()['clean'])
        self.assertEqual(self.d.cleanup_eligible()['files'],0);self.assertTrue(self.edit.exists())

class TextLayoutTest(unittest.TestCase):
    def test_hybrid_overlay_bounds(self):
        from PIL import Image
        from darkshorts_studio import composer as m
        candidates=[Path('C:/Windows/Fonts/arialbd.ttf'),Path('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf')]
        font=next((p for p in candidates if p.is_file()),None)
        if not font:self.skipTest('Fonte de teste indisponível')
        with tempfile.TemporaryDirectory() as tmp:
            for hook,size in [('Olha o desfecho dessa jogada!',48),('W'*100,76),('ATORDOAMENTO E ELIMINAÇÃO '+('NO FORTNITE! '*8),76)]:
                meta=m.hybrid_text_overlays(Path(tmp),font,hook,{'font_size':size})
                for name in ('label_overlay.png','hook_overlay.png'):
                    with Image.open(Path(tmp)/name) as image:
                        self.assertEqual(image.size,(1080,300));b=image.getbbox()
                        self.assertIsNotNone(b)
                        self.assertGreaterEqual(b[0],24);self.assertGreaterEqual(b[1],24);self.assertLessEqual(b[2],1057);self.assertLessEqual(b[3],277)
                self.assertTrue(meta['lines'])




class EncoderTest(unittest.TestCase):
    def setUp(self):
        from darkshorts_studio.encoder import EncoderSession
        self.session_class=EncoderSession
        self.tmp=tempfile.TemporaryDirectory()
        self.output=Path(self.tmp.name)/'result.partial.mp4'
        self.cmd=['ffmpeg','-i','input.mp4','-map','0:v:0',str(self.output)]
        self.log=[]
    def tearDown(self):self.tmp.cleanup()
    def session(self,mode,available):
        s=self.session_class(mode,ffmpeg='ffmpeg',log=self.log.append)
        s.probe=lambda m:{'available':m in available,'reason':'simulated'}
        return s
    def test_cpu_preference_never_uses_gpu(self):
        s=self.session('cpu',{'nvidia','cpu'})
        calls=[]
        old=s.probe
        s.probe=lambda m:(calls.append(m),old(m))[1]
        self.assertEqual(s.choose(),'cpu');self.assertEqual(calls,['cpu'])
    def test_auto_order_and_gpu_profile(self):
        s=self.session('auto',{'intel','cpu','amd'})
        self.assertEqual(s.choose(),'amd')
        from darkshorts_studio.encoder import encoder_args
        self.assertIn('h264_nvenc',encoder_args('nvidia',20))
        self.assertNotIn('-crf',encoder_args('nvidia',20))
        self.assertIn('-crf',encoder_args('cpu',20))
    def test_manual_unavailable_falls_back(self):
        s=self.session('nvidia',{'cpu'})
        calls=[]
        def render(cmd,cwd=None):
            calls.append(cmd)
            self.output.write_bytes(b'video')
        result=s.render(self.cmd,runner=render)
        self.assertTrue(result['fallback'])
        self.assertEqual(result['selected'],'libx264')
        self.assertIn('libx264',calls[0]);self.assertEqual(len(calls),1)
    def test_runtime_fallback_cleans_partial_and_records(self):
        s=self.session('nvidia',{'nvidia','cpu'});calls=[]
        def render(cmd,cwd=None):
            self.assertFalse(self.output.exists())
            calls.append(cmd)
            self.output.write_bytes(b'partial' if 'h264_nvenc' in cmd else b'final')
            if 'h264_nvenc' in cmd:raise subprocess.CalledProcessError(1,cmd)
        result=s.render(self.cmd,runner=render)
        self.assertEqual(len(calls),2);self.assertEqual(self.output.read_bytes(),b'final')
        self.assertEqual(result['selected'],'libx264');self.assertTrue(result['fallback'])
        self.assertEqual([a['status'] for a in result['attempts']],['failed','ok'])
        self.assertEqual(s.choose(),'cpu')
    def test_interrupt_never_falls_back(self):
        s=self.session('auto',{'nvidia','cpu'});calls=[]
        def render(cmd,cwd=None):
            calls.append(cmd);self.output.write_bytes(b'partial');raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):s.render(self.cmd,runner=render)
        self.assertEqual(len(calls),1);self.assertFalse(self.output.exists())
    def test_existing_destination_is_preserved(self):
        s=self.session('cpu',{'cpu'});self.output.write_bytes(b'previous')
        with self.assertRaises(ValueError):s.render(self.cmd)
        self.assertEqual(self.output.read_bytes(),b'previous')
    def test_cpu_failure_not_retried(self):
        s=self.session('cpu',{'cpu'});calls=[]
        def render(cmd,cwd=None):
            calls.append(cmd);self.output.write_bytes(b'partial');raise subprocess.CalledProcessError(1,cmd)
        with self.assertRaises(subprocess.CalledProcessError):s.render(self.cmd,runner=render)
        self.assertEqual(len(calls),1);self.assertFalse(self.output.exists())
    def test_encoder_listing_does_not_equal_gpu_support(self):
        s=self.session_class('auto',ffmpeg='ffmpeg',log=self.log.append)
        s._listed={'h264_nvenc'}
        fake=subprocess.CompletedProcess([],1,'','missing driver')
        with patch('darkshorts_studio.encoder.subprocess.run',return_value=fake) as call:
            r=s.probe('nvidia');self.assertTrue(r['listed']);self.assertFalse(r['available'])
            self.assertEqual(s.probe('nvidia'),r);self.assertEqual(call.call_count,1)

class HardwareRouteTest(unittest.TestCase):
    def test_hardware_endpoint_and_saved_queue_preference(self):
        from darkshorts_studio import dashboard as d
        with tempfile.TemporaryDirectory() as tmp,patch.object(d,'WORK',Path(tmp)):
            server=d.ThreadingHTTPServer(('127.0.0.1',0),d.Handler)
            t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
            base='http://127.0.0.1:'+str(server.server_port)
            def post(path,body,token=True):
                req=urllib.request.Request(base+path,data=body.encode(),headers={'X-Token':d.TOKEN if token else 'x'})
                return urllib.request.urlopen(req)
            try:
                folder=d.WORK/'input'/'gameplays';folder.mkdir(parents=True)
                (folder/'test.mp4').write_bytes(b'x')
                body='video=test.mp4&source=new&count=2&mode=editorial&quality=balanced&layout=hibrido&encoder=nvidia'
                with post('/start',body) as response:self.assertEqual(response.status,200)
                self.assertEqual(d.queue_snapshot()[1][0]['encoder'],'nvidia')
                with self.assertRaises(urllib.error.HTTPError) as err:post('/start',body.replace('nvidia','invalid'))
                self.assertEqual(err.exception.code,400);err.exception.close()
                with self.assertRaises(urllib.error.HTTPError) as err:post('/hardware-test','{}',False)
                self.assertEqual(err.exception.code,403);err.exception.close()
                with patch.object(d,'diagnose',return_value={'encoders':[],'recommended':'libx264'}):
                    with post('/hardware-test','{}') as r:self.assertEqual(json.load(r)['recommended'],'libx264')
                self.assertFalse(d.HARDWARE_TEST)
                with patch.object(d,'job',{'status':'running','log':''}):
                    with self.assertRaises(urllib.error.HTTPError) as err:post('/hardware-test','{}')
                    self.assertEqual(err.exception.code,409);err.exception.close()
                with patch.object(d,'HARDWARE_TEST',True):self.assertIsNone(d.claim_task())
            finally:
                server.shutdown();server.server_close();t.join(5)



class RevisionIntervalTest(unittest.TestCase):
    def setUp(self):
        from darkshorts_studio import dashboard as d
        self.d=d
    def interval(self,a,b,duration=19.866667):
        return self.d.revision_interval({'trim_mode':'custom','start':str(a),'end':str(b)},duration)
    def test_preserve_original_without_times(self):
        self.assertEqual(self.d.revision_interval({'trim_mode':'keep'},19.866667),(0,19.866667))
        self.assertEqual(self.d.revision_interval({'trim_mode':'keep','start':'invalid','end':'invalid'},0.8),(0,0.8))
    def test_fractional_and_rounded_end(self):
        self.assertEqual(self.interval(1,19.866667),(1,19.866667))
        self.assertEqual(self.interval(1,19.9),(1,19.866667))
        self.assertEqual(self.interval(1,20),(1,19.866667))
        self.assertEqual(self.interval(0,19.867),(0,19.866667))
        self.assertEqual(self.interval(1.337,18.75),(1.337,18.75))
        self.assertEqual(self.interval(0,19.9,19.899999999999977),(0,19.899999999999977))
    def test_minimum_one_second_and_floating_point_precision(self):
        self.assertEqual(self.interval(8.3,9.3),(8.3,9.3))
        self.assertEqual(self.interval(17.866667,18.866667),(17.866667,18.866667))
        with self.assertRaisesRegex(ValueError,'pelo menos 1 segundo'):self.interval(19.2,20)
    def test_invalid_bounds_and_bad_input(self):
        for a,b,msg in [(-1,10,'início'),(20,21,'início'),(5,5,'maior'),(7,6,'maior'),(0,20.1,'ultrapassa'),(0,21,'ultrapassa'),('nan',10,'válidos'),(0,'inf','válidos'),('',10,'Informe')]:
            with self.subTest(a=a,b=b):
                with self.assertRaisesRegex(ValueError,msg):self.interval(a,b)
        with self.assertRaisesRegex(ValueError,'Modo'):self.d.revision_interval({'trim_mode':'unknown'},20)
    def test_duration_prefers_video_stream_over_rounded_manifest(self):
        def result(data):
            return subprocess.CompletedProcess([],0,json.dumps(data),'')
        with patch.object(self.d.subprocess,'run',return_value=result({'streams':[{'duration':'19.866667'}],'format':{'duration':'20.0'}})):
            self.assertEqual(self.d.revision_duration('clip.mp4',{'duration_seconds':19.9}),19.866667)
        with patch.object(self.d.subprocess,'run',return_value=result({'streams':[{'duration':'N/A'}],'format':{'duration':'20.0'}})):
            self.assertEqual(self.d.revision_duration('clip.mp4',{'duration_seconds':19.9}),20)
        with patch.object(self.d.subprocess,'run',return_value=result({'streams':[]})):
            with self.assertRaisesRegex(ValueError,'medir a duração'):self.d.revision_duration('clip.mp4',{'duration_seconds':19.9})
    def test_edit_info_and_reedit_routes(self):
        import urllib.parse
        d=self.d
        folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup)
        video=Path(folder.name)/'video.mp4';video.write_bytes(b'fixture')
        row={'id':'test','clip_id':'clip_001','file':'video.mp4','path':str(video)}
        plan={'title':'Título','hook':'Gancho'}
        clip={'duration_seconds':19.89999999}
        final={'videos':[{'clip_id':'clip_001','layout':'hibrido'}],'mode':'editorial'}
        with patch.object(d,'edit_context',return_value=(row,plan,clip,Path('clip.mp4'),final)),patch.object(d,'revision_duration',return_value=19.866667),patch.object(d,'revision_worker') as worker,patch.object(d,'job',{'status':'idle','log':''}):
            server=d.ThreadingHTTPServer(('127.0.0.1',0),d.Handler)
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            base='http://127.0.0.1:'+str(server.server_port)
            params={'id':'test','layout':'hibrido','mode':'editorial','title':'Teste','hook':'Gancho','accent':'#ffffff','text_color':'#ffffff','background':'#000000','font_size':'50'}
            def post(**extra):
                req=urllib.request.Request(base+'/reedit',data=urllib.parse.urlencode(dict(params,**extra)).encode(),headers={'X-Token':d.TOKEN})
                return urllib.request.urlopen(req)
            try:
                with urllib.request.urlopen(base+'/edit-info?id=test') as r:self.assertEqual(json.load(r)['duration'],19.866667)
                with post(trim_mode='keep') as r:self.assertEqual(r.status,200)
                for _ in range(100):
                    if worker.called:break
                    time.sleep(.01)
                args=worker.call_args.args
                self.assertEqual(args[-2:],(0,19.866667));self.assertEqual(args[-3]['trim_mode'],'keep')
                d.job['status']='idle';worker.reset_mock()
                with post(trim_mode='custom',start='1',end='20',hook_duration_seconds='1.25') as r:self.assertEqual(r.status,200)
                for _ in range(100):
                    if worker.called:break
                    time.sleep(.01)
                args=worker.call_args.args
                self.assertEqual(args[-2:],(1,19.866667));self.assertEqual(args[-3]['trim_mode'],'custom');self.assertEqual(args[-3]['hook_duration_seconds'],1.25)
                d.job['status']='idle';worker.reset_mock()
                with self.assertRaises(urllib.error.HTTPError) as err:post(trim_mode='custom',start='1',end='25')
                self.assertEqual(err.exception.code,400);self.assertIn('ultrapassa',json.load(err.exception)['message']);err.exception.close()
                worker.assert_not_called()
            finally:
                server.shutdown();server.server_close();thread.join(5)

if __name__=='__main__':unittest.main(verbosity=2)
