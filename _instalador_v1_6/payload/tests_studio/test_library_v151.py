"""V1.5.1: safe final-only deletion, metadata preservation and real posters."""
from contextlib import closing
import io
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.request
import urllib.error
import zipfile
from darkshorts_studio import dashboard as d, maintenance as m, shorts_library as lib

class LibraryTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.work=Path(self.tmp.name)/'workspace';self.work.mkdir()
        self.addCleanup(patch.stopall)
        patch.object(d,'WORK',self.work).start()
        patch.object(d,'job',{'status':'idle','log':''}).start()
        self.source=self.file('input/gameplays/game.mp4',b'original')
        self.clip=self.file('analysis/game/clip.mp4',b'clip')
        self.one=self.file('analysis/game/edicoes/run/finalizados/a/one.mp4',b'first output')
        self.two=self.file('analysis/game/edicoes/run/finalizados/a/two.mp4',b'other output')
        self.final=self.one.parent/'final_manifest.json'
        d.write_json(self.final,{'videos':[{'file':p.name,'clip_id':p.stem,'title':p.stem,'status':'rendered'} for p in (self.one,self.two)]})
        self.run=self.file('pipeline_runs/run/pipeline_manifest.json',json.dumps({'video':str(self.source),'status':'completed','final_manifests':[str(self.final)]}).encode())
        self.key=lib.video_id(self.one);self.other=lib.video_id(self.two)
        d.gallery_rows()
        with d.database() as db:
            db.execute('INSERT INTO reviews VALUES (?,?)',(self.key,'Rejeitado'))
            db.execute('INSERT INTO reviews VALUES (?,?)',(self.other,'Aprovado'))
    def file(self,name,data):
        p=self.work/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data);return p
    def test_delete_rejected_preserves_manifest_and_other_files(self):
        before=self.run.read_bytes(),self.final.read_bytes()
        result=d.delete_short(self.key,True)
        self.assertEqual(result['bytes'],12)
        self.assertFalse(self.one.exists())
        self.assertEqual(before,(self.run.read_bytes(),self.final.read_bytes()))
        for p,expected in [(self.clip,b'clip'),(self.source,b'original'),(self.two,b'other output')]:self.assertEqual(p.read_bytes(),expected)
        self.assertEqual([r['id'] for r in d.gallery_rows()],[self.other])
        record=d.deleted_short_history()[0]
        self.assertEqual(record['review'],'Rejeitado')
        self.assertEqual(record['file'],'one.mp4')
        with d.database() as db:self.assertEqual(db.execute('SELECT decision FROM reviews WHERE id=?',(self.key,)).fetchone()[0],'Rejeitado')
        audit=m.audit(self.work)
        self.assertEqual(audit['counts']['deleted_finals'],1)
        self.assertEqual(audit['issue_count'],0)
        state=d.storage_snapshot()['projects'][0]
        self.assertEqual(state['deleted'],1);self.assertEqual(state['shorts'],2)
        self.assertNotIn('ausente',state['reason'])
    def test_delete_approved_export_preserves_download_and_publication(self):
        with d.database() as db:db.execute("UPDATE reviews SET decision='Aprovado' WHERE id=?",(self.key,))
        batch=d.export_batch([self.key]);d.set_publication(self.key,'YouTube',True)
        package=batch['package'];path=d.export_download_path(package,self.key,'video')
        original=path.read_bytes()
        d.delete_short(self.key,True)
        self.assertEqual(path.read_bytes(),original)
        self.assertTrue(d.export_status()[self.key]['exported'])
        self.assertIn('YouTube',d.export_status()[self.key]['publications'])
        out=io.BytesIO();d.write_export_zip(out,d.export_zip_files(package))
        with zipfile.ZipFile(out) as z:self.assertEqual(z.read(path.name),original)
        self.assertEqual(m.audit(self.work)['issue_count'],0)
    def test_pending_can_be_deleted_and_not_exported_or_edited(self):
        with d.database() as db:db.execute("UPDATE reviews SET decision='Pendente' WHERE id=?",(self.key,))
        d.delete_short(self.key,True)
        self.assertEqual(d.deleted_short_history()[0]['review'],'Pendente')
        for fn in [lambda:d.export_batch([self.key]),lambda:d.edit_context(self.key),lambda:d.delete_short(self.key,True)]:
            with self.assertRaises(ValueError):fn()
    def test_confirmation_id_and_busy_guards(self):
        for key,conf in [(self.key,False),(self.key,1),('../one.mp4',True),('0'*64,True)]:
            with self.assertRaises(ValueError):d.delete_short(key,conf)
        d.job['status']='running'
        with self.assertRaises(ValueError):d.delete_short(self.key,True)
        d.job['status']='idle';d.EXPORT_LOCK.acquire()
        try:
            with self.assertRaises(ValueError):d.delete_short(self.key,True)
        finally:d.EXPORT_LOCK.release()
        self.assertTrue(self.one.exists());self.assertEqual(d.deleted_short_history(),[])
    def test_unlink_failure_preserves_file_and_no_deleted_record(self):
        orig=Path.unlink
        def fail(p,*args,**kwargs):
            if p==self.one:raise PermissionError('locked')
            return orig(p,*args,**kwargs)
        with patch.object(Path,'unlink',fail):
            with self.assertRaisesRegex(ValueError,'Feche o player'):d.delete_short(self.key,True)
        self.assertTrue(self.one.exists());self.assertEqual(d.deleted_short_history(),[])
        self.assertEqual(lib.read_deletions(self.work),{})
    def test_broken_link_or_non_final_folder_refused(self):
        self.one.unlink()
        try:self.one.symlink_to(self.clip)
        except (OSError,NotImplementedError):self.skipTest('symlink indisponível')
        with self.assertRaises(ValueError):d.delete_short(lib.video_id(self.clip),True)
        self.assertEqual(self.clip.read_bytes(),b'clip')
    def test_external_missing_distinct_from_intentional_and_restored(self):
        d.delete_short(self.key,True)
        self.two.unlink()
        self.assertEqual(m.audit(self.work)['issue_count'],1)
        self.one.write_bytes(b'restored')
        self.assertIn(self.key,[r['id'] for r in d.gallery_rows()])
        self.assertEqual(d.deleted_short_history(),[])
        self.assertEqual(m.audit(self.work)['counts']['deleted_finals'],0)
    def test_backup_contains_deletion_history(self):
        d.delete_short(self.key,True)
        dest=self.work.parent/'backup.zip';m.make_settings_backup(self.work,dest)
        with zipfile.ZipFile(dest) as z:
            dbp=self.work.parent/'copy.sqlite3';dbp.write_bytes(z.read('reviews.sqlite3'))
        with closing(sqlite3.connect(dbp)) as db:
            self.assertEqual(db.execute('SELECT video_id FROM short_deletions').fetchone()[0],self.key)
    @unittest.skipUnless(shutil.which('ffmpeg'),'FFmpeg necessário')
    def test_real_thumbnail_jpeg_cache_and_cleanup(self):
        from PIL import Image
        subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','testsrc2=size=180x320:rate=10','-t','2','-c:v','libx264','-pix_fmt','yuv420p',str(self.one)],check=True,timeout=30)
        row=next(r for r in d.gallery_rows() if r['id']==self.key)
        poster=lib.thumbnail(self.work,row)
        with Image.open(poster) as im:self.assertEqual(im.format,'JPEG');self.assertLessEqual(im.width,360);self.assertLessEqual(im.height,640)
        with patch.object(lib.subprocess,'run',side_effect=AssertionError('cache deveria ser reutilizado')):
            self.assertEqual(lib.thumbnail(self.work,row),poster)
        d.delete_short(self.key,True);self.assertFalse(poster.exists())
    def test_http_delete_auth_and_history(self):
        server=d.ThreadingHTTPServer(('127.0.0.1',0),d.Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        base='http://127.0.0.1:'+str(server.server_port)
        def post(token,confirm=True):
            return urllib.request.urlopen(urllib.request.Request(base+'/delete-short',data=json.dumps({'id':self.key,'confirm':confirm}).encode(),headers={'X-Token':token,'Content-Type':'application/json'}))
        try:
            for token,confirm,code in [('wrong',True,403),(d.TOKEN,False,409)]:
                with self.assertRaises(urllib.error.HTTPError) as err:post(token,confirm)
                self.assertEqual(err.exception.code,code);err.exception.close()
            with post(d.TOKEN) as response:self.assertEqual(response.status,200)
            with urllib.request.urlopen(base+'/deleted-shorts') as response:self.assertEqual(json.load(response)[0]['id'],self.key)
            for route in ('/media','/thumbnail'):
                with self.assertRaises(urllib.error.HTTPError) as err:urllib.request.urlopen(base+route+'?id='+self.key)
                self.assertEqual(err.exception.code,404);err.exception.close()
        finally:server.shutdown();server.server_close();thread.join(5)
