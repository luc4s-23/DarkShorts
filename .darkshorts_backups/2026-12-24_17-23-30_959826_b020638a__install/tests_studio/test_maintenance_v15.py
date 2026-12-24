"""V1.5.1: on-demand audit, backup, timing and authenticated downloads."""
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.request
import urllib.error
import urllib.parse
import zipfile

from darkshorts_studio import dashboard as d
from darkshorts_studio import maintenance as m


class MaintenanceTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.work=self.root/'workspace';self.work.mkdir()
        self.db=self.work/'reviews.sqlite3'
        with sqlite3.connect(self.db) as con:
            con.execute('CREATE TABLE reviews(id TEXT PRIMARY KEY, decision TEXT)')
            con.execute('INSERT INTO reviews VALUES (?,?)',('a','Aprovado'))
            con.execute('CREATE TABLE presets(name TEXT PRIMARY KEY,data TEXT)')
            con.execute('INSERT INTO presets VALUES (?,?)',('original','{}'))
        con.close()
        self.server=None

    def tearDown(self):
        if self.server:
            self.server.shutdown();self.server.server_close()
        self.temp.cleanup()

    def file(self,path,data=b'fixture'):
        dest=self.work/path;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(data);return dest

    def manifest(self,path,data):
        return self.file(path,json.dumps(data).encode())

    def test_database_check_is_read_only(self):
        original=self.db.read_bytes()
        self.assertEqual(m.database_check(self.work)['status'],'ok')
        self.assertEqual(self.db.read_bytes(),original)
        self.db.unlink()
        self.assertEqual(m.database_check(self.work)['status'],'warning')
        self.assertFalse(self.db.exists())

    def test_invalid_database_reported_without_rewrite(self):
        self.db.write_bytes(b'not SQLite')
        self.assertEqual(m.database_check(self.work)['status'],'error')
        self.assertEqual(self.db.read_bytes(),b'not SQLite')

    def test_storage_scan_counts_sizes_and_ignores_links(self):
        self.file('input/gameplays/test.mp4',b'a'*100)
        self.file('exports/example/clip.mp4',b'b'*22)
        self.file('analysis/project/frame.jpg',b'c'*5)
        self.file('misc.dat',b'd'*3)
        outside=self.root/'outside';outside.mkdir();(outside/'x').write_bytes(b'e'*1024)
        link=self.work/'linked'
        try:link.symlink_to(outside,target_is_directory=True)
        except OSError:link=None
        result=m.storage_breakdown(self.work)
        by={x['label']:x['bytes'] for x in result['buckets']}
        self.assertEqual(by['Entradas e gameplays'],100)
        self.assertEqual(by['Exportações'],22)
        self.assertEqual(by['Análises e vídeos produzidos'],5)
        self.assertEqual(by['Outros arquivos do workspace'],3)
        if link:self.assertGreaterEqual(result['skipped_links'],1)
        self.assertEqual(result['used_workspace_bytes'],self.db.stat().st_size+130)

    def test_low_space_thresholds(self):
        from collections import namedtuple
        Disk=namedtuple('Disk','total used free')
        for free,expected in [(m.GIB,'critical'),(5*m.GIB,'warning'),(20*m.GIB,'ok')]:
            with patch.object(m,'disk_usage',return_value=Disk(100*m.GIB,100*m.GIB-free,free)):
                self.assertEqual(m.storage_breakdown(self.work)['level'],expected)

    def test_audit_old_and_timed_runs(self):
        video=self.file('analysis/run/final.mp4')
        final=self.manifest('analysis/run/final_manifest.json',{'videos':[{'file':video.name,'status':'rendered'}]})
        self.manifest('pipeline_runs/old/pipeline_manifest.json',{'status':'completed','final_manifests':[str(final)]})
        self.manifest('pipeline_runs/new/pipeline_manifest.json',{'status':'completed','video':'game.mp4','elapsed_seconds':12.25,
            'stages':[{'module':'editor','elapsed_seconds':3},{'module':'editor','elapsed_seconds':4},{'module':'composer','elapsed_seconds':2},{'module':'bad','elapsed_seconds':-1}],
            'final_manifests':[str(final)]})
        p=self.manifest('exports/lot/export_manifest.json',{'package':'lot','items':[{'video_file':'clip.mp4','text_file':'clip.txt','size_bytes':7}]})
        self.file('exports/lot/clip.mp4');self.file('exports/lot/clip.txt')
        before={x:x.read_bytes() for x in (p,final,video)}
        result=m.audit(self.work)
        self.assertEqual(result['issue_count'],0)
        self.assertEqual(result['counts']['readable_finals'],2)
        self.assertEqual(result['counts']['complete_exports'],1)
        self.assertEqual((result['timed_runs'],result['legacy_runs']),(1,1))
        self.assertEqual(result['recent'][0]['stages'],{'editor':7,'composer':2})
        self.assertEqual({x:x.read_bytes() for x in before},before)

    def test_audit_missing_and_outside_refs(self):
        external=self.root/'outside.json';external.write_text('{"videos":[]}')
        final=self.manifest('analysis/run/final_manifest.json',{'videos':[{'file':'missing.mp4','status':'rendered'}]})
        self.manifest('pipeline_runs/run/pipeline_manifest.json',{'status':'completed','final_manifests':[str(final),str(external)]})
        self.file('pipeline_runs/broken/pipeline_manifest.json',b'{bad')
        self.manifest('exports/lost/export_manifest.json',{'package':'lost','items':[{'video_file':'no.mp4','text_file':'no.txt','size_bytes':100}]})
        result=m.audit(self.work)
        self.assertEqual(result['issue_count'],4)
        self.assertEqual(result['counts']['invalid_manifests'],2)
        self.assertEqual(result['counts']['readable_finals'],0)
        self.assertEqual(result['counts']['complete_exports'],0)
        self.assertTrue(external.exists())

    def test_backup_has_consistent_database_assets_and_hashes_no_videos(self):
        asset=self.file('visual_assets/'+'a'*32+'.png',b'asset')
        self.file('visual_assets/unrecognized.txt',b'private other')
        self.file('input/gameplays/original.mp4',b'video')
        self.file('analysis/run/final.mp4',b'video2')
        self.file('pipeline_runs/run/pipeline_manifest.json',b'manifest')
        original=self.db.read_bytes()
        dest=self.root/'config.zip'
        manifest=m.make_settings_backup(self.work,dest)
        self.assertEqual(self.db.read_bytes(),original)
        with zipfile.ZipFile(dest) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(set(z.namelist()),{'reviews.sqlite3','visual_assets/'+asset.name,'backup_manifest.json'})
            self.assertEqual(json.loads(z.read('backup_manifest.json')),manifest)
            for item in manifest['files']:
                self.assertEqual(hashlib.sha256(z.read(item['file'])).hexdigest(),item['sha256'])
            restored=self.root/'copy.sqlite3';restored.write_bytes(z.read('reviews.sqlite3'))
        with sqlite3.connect(restored) as c:
            self.assertEqual(c.execute('SELECT decision FROM reviews').fetchone(),('Aprovado',))
            self.assertEqual(c.execute('SELECT name FROM presets').fetchone(),('original',))
        c.close()
        with self.assertRaises(ValueError):m.make_settings_backup(self.work,dest)

    def test_backup_captures_committed_wal(self):
        with sqlite3.connect(self.db) as con:
            con.execute('PRAGMA journal_mode=WAL')
            con.execute('INSERT INTO reviews VALUES (?,?)',('b','Rejeitado'));con.commit()
            dest=self.root/'wal.zip';m.make_settings_backup(self.work,dest)
            with zipfile.ZipFile(dest) as z:
                restored=self.root/'walcopy.sqlite3';restored.write_bytes(z.read('reviews.sqlite3'))
            with sqlite3.connect(restored) as copy:
                self.assertEqual(copy.execute('SELECT count(*) FROM reviews').fetchone()[0],2)
            copy.close()
        con.close()

    def test_bad_backup_does_not_leave_partial(self):
        self.db.write_bytes(b'corrupt')
        dest=self.root/'bad.zip'
        with self.assertRaises((ValueError,sqlite3.Error)):m.make_settings_backup(self.work,dest)
        self.assertFalse(dest.exists())

    def test_health_and_form_backup_authenticated(self):
        with patch.object(d,'WORK',self.work):
            self.server=d.ThreadingHTTPServer(('127.0.0.1',0),d.Handler)
            threading.Thread(target=self.server.serve_forever,daemon=True).start()
            base='http://127.0.0.1:'+str(self.server.server_port)
            def post(path,data,headers=None):
                return urllib.request.urlopen(urllib.request.Request(base+path,data=data,headers=headers or {}))
            for route in ('/maintenance-health','/maintenance-backup'):
                with self.assertRaises(urllib.error.HTTPError) as err:post(route,b'{}')
                self.assertEqual(err.exception.code,403);err.exception.close()
            with post('/maintenance-health',b'{}',{'X-Token':d.TOKEN}) as res:
                health=json.load(res);self.assertEqual(health['database']['status'],'ok')
                self.assertEqual(health['version'],'1.5.1')
            body=urllib.parse.urlencode({'token':d.TOKEN}).encode()
            with post('/maintenance-backup',body,{'Content-Type':'application/x-www-form-urlencoded'}) as res:
                self.assertEqual(res.headers['Content-Type'],'application/zip')
                data=res.read()
                self.assertEqual(int(res.headers['Content-Length']),len(data))
            with zipfile.ZipFile(io.BytesIO(data)) as z:self.assertIsNone(z.testzip())
            self.assertFalse(list(self.work.rglob('*.zip')))


if __name__=='__main__':unittest.main()
