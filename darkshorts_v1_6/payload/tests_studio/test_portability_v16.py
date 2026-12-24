"""Offline project migration, using tiny synthetic files (no user files)."""
from contextlib import closing
import hashlib
import json
from pathlib import Path, PureWindowsPath
import shutil
import socket
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from darkshorts_studio import portability as p, dashboard as d, shorts_library as lib

class PortabilityTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name).resolve()
        self.root=self.base/'origem'
        self.work=self.root/'workspace'
        self.work.mkdir(parents=True)
        self.target=self.base/'destino com espaço'
        self.target.mkdir()
        self.bundle=self.base/'copia'
        self.old=PureWindowsPath(r'D:\Projeto antigo\workspace')
        self.rel='analysis/game/final/one.mp4'
        self.rel2='analysis/game/final/two.mp4'
        self.manifest='analysis/game/final/final_manifest.json'
        self.video='input/gameplays/game.mp4'
        self.one=self.file(self.rel,b'video final')
        self.file(self.video,b'gameplay')
        self.file('visual_assets/abc.png',b'asset')
        self.file('thumbnails/cache.jpg',b'cached')
        self.key=self.oldkey(self.rel)
        self.key2=self.oldkey(self.rel2)
        self.doc(self.manifest,{'videos':[{'status':'rendered','file':'one.mp4','clip_id':'one','title':'Short 1'},
                                         {'status':'rendered','file':'two.mp4','clip_id':'two','title':'Short 2'}]})
        self.doc('pipeline_runs/run/pipeline_manifest.json',{'status':'completed','video':self.oldpath(self.video),
                 'final_manifests':[self.oldpath(self.manifest)]})
        self.doc('pipeline_runs/revision/pipeline_manifest.json',{'status':'completed','video':'one.mp4',
                 'parent_video':self.key,'final_manifests':[]})
        self.doc('analysis/game/analysis_manifest.json',{'video':self.oldpath(self.video)})
        self.pkg='2026-12-24_12-00-00_123456__shorts_12345678'
        self.doc('exports/'+self.pkg+'/export_manifest.json',{'package':self.pkg,'items':[
            {'video_id':self.key,'source_run':'run','source_file':'one.mp4','video_file':'one.mp4','text_file':'one.txt','size_bytes':11}]})
        self.file('exports/'+self.pkg+'/one.mp4',b'video final')
        self.file('exports/'+self.pkg+'/one.txt',b'legenda')
        with closing(sqlite3.connect(self.work/p.DB)) as db,db:
            db.executescript("""
            CREATE TABLE reviews(id TEXT PRIMARY KEY,decision TEXT);
            CREATE TABLE publications(video_id TEXT,platform TEXT,published_at TEXT,PRIMARY KEY(video_id,platform));
            CREATE TABLE publication_drafts(video_id TEXT PRIMARY KEY,data TEXT,updated_at TEXT);
            CREATE TABLE production_queue(id INTEGER PRIMARY KEY,args TEXT,status TEXT);
            CREATE TABLE queue_settings(key TEXT PRIMARY KEY,value TEXT);
            CREATE TABLE storage_settings(key TEXT PRIMARY KEY,value TEXT);
            CREATE TABLE presets(name TEXT PRIMARY KEY,data TEXT);
            INSERT INTO queue_settings VALUES ('paused','0');
            INSERT INTO storage_settings VALUES ('auto_cleanup','1');
            INSERT INTO presets VALUES ('teste','{"layout":"hibrido"}');
            """)
            lib.create_deletion_table(db)
            db.executemany('INSERT INTO reviews VALUES (?,?)',[(self.key,'Aprovado'),(self.key2,'Rejeitado'),('z'*64,'Pendente')])
            db.execute('INSERT INTO publications VALUES (?,?,?)',(self.key,'YouTube','2026-12-24'))
            db.execute('INSERT INTO publication_drafts VALUES (?,?,?)',(self.key,'{"title":"Personalizado"}','2026-12-24'))
            db.execute('INSERT INTO short_deletions VALUES (?,?,?,?,?,?,?)',(self.key2,self.oldpath(self.rel2),'run','Short 2','Rejeitado','2026-12-24',99))
            db.execute('INSERT INTO production_queue VALUES (?,?,?)',(1,json.dumps(['--video',self.oldpath(self.video)]),'queued'))
            db.execute('INSERT INTO production_queue VALUES (?,?,?)',(2,json.dumps(['--manifest',self.oldpath('analysis/game/analysis_manifest.json')]),'queued'))

    def oldpath(self,rel):return str(self.old.joinpath(*rel.split('/')))
    def oldkey(self,rel):return hashlib.sha256(self.oldpath(rel).encode()).hexdigest()
    def file(self,rel,data):
        path=self.work/rel;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data);return path
    def doc(self,rel,obj):return self.file(rel,json.dumps(obj).encode())
    def make(self):return p.create(self.root,self.bundle,lambda _:None)
    def recover(self):return p.restore(self.target,self.bundle,lambda _:None)

    def test_full_transfer_historical_windows_paths_and_ids(self):
        before=p.digest(self.work/p.DB)
        meta=self.make()
        self.assertNotIn('thumbnails/cache.jpg',meta['files'])
        self.assertEqual(p.inspect(self.bundle)['arquivos'],len(meta['files']))
        self.assertEqual(before,p.digest(self.work/p.DB))
        result=self.recover()
        work=self.target/'workspace'
        key=lib.video_id(work/self.rel);key2=lib.video_id(work/self.rel2)
        self.assertEqual(result['ids_historicos_sem_correspondencia'],1)
        self.assertEqual((work/self.rel).read_bytes(),b'video final')
        self.assertEqual((work/self.video).read_bytes(),b'gameplay')
        self.assertFalse((work/self.rel2).exists())
        self.assertEqual(p.read_json(work/'pipeline_runs/revision/pipeline_manifest.json')['parent_video'],key)
        self.assertEqual(p.read_json(work/'pipeline_runs/run/pipeline_manifest.json')['final_manifests'],[str(work/self.manifest)])
        with closing(sqlite3.connect(work/p.DB)) as db:
            self.assertEqual(db.execute('SELECT decision FROM reviews WHERE id=?',(key,)).fetchone(),('Aprovado',))
            self.assertEqual(db.execute('SELECT platform FROM publications WHERE video_id=?',(key,)).fetchone(),('YouTube',))
            self.assertEqual(db.execute('SELECT data FROM publication_drafts WHERE video_id=?',(key,)).fetchone(),('{"title":"Personalizado"}',))
            self.assertEqual(db.execute('SELECT path FROM short_deletions WHERE video_id=?',(key2,)).fetchone(),(str(work/self.rel2),))
            self.assertEqual(db.execute("SELECT value FROM queue_settings WHERE key='paused'").fetchone(),('1',))
            self.assertEqual(db.execute("SELECT value FROM storage_settings WHERE key='auto_cleanup'").fetchone(),('0',))
            args=[json.loads(r[0]) for r in db.execute('SELECT args FROM production_queue ORDER BY id')]
            self.assertEqual(args,[['--video',str(work/self.video)],['--manifest',str(work/'analysis/game/analysis_manifest.json')]])
            self.assertEqual(db.execute('SELECT name FROM presets').fetchone(),('teste',))
        with patch.object(d,'WORK',work):
            rows=d.gallery_rows(include_deleted=True)
            self.assertEqual({r['id']:r['deleted'] for r in rows},{key:False,key2:True})
        self.assertEqual(p.read_json(work/'exports'/self.pkg/'export_manifest.json')['items'][0]['video_id'],key)
        self.assertEqual(p.digest(self.work/p.DB),before)
        self.assertEqual(p.inspect(self.bundle)['arquivos'],len(meta['files']))

    def test_refuses_nonempty_destination(self):
        self.make()
        dst=self.target/'workspace';dst.mkdir();sentinel=dst/'keep.txt';sentinel.write_text('keep')
        with self.assertRaisesRegex(p.TransferError,'não está vazio'):self.recover()
        self.assertEqual(sentinel.read_text(),'keep')

    def test_corruption_blocks_restore_without_workspace(self):
        self.make()
        (self.bundle/'workspace'/self.rel).write_bytes(b'wrong')
        with self.assertRaisesRegex(p.TransferError,'Integridade'):self.recover()
        self.assertFalse((self.target/'workspace').exists())

    def test_missing_file_detected(self):
        self.make();(self.bundle/'workspace'/self.rel).unlink()
        with self.assertRaisesRegex(p.TransferError,'Inventário'):self.recover()

    def test_rejects_traversal_and_windows_reserved_names(self):
        for rel in ('../outside','x/../../outside','x\\foo','C:/foo','x/NUL.txt','x/a:stream','x/COm1','a//b'):
            with self.subTest(rel=rel),self.assertRaises(p.TransferError):p.relative(rel)

    def test_active_queue_refuses_create(self):
        with closing(sqlite3.connect(self.work/p.DB)) as db,db:db.execute("UPDATE production_queue SET status='running'")
        with self.assertRaisesRegex(p.TransferError,'produção ativa'):self.make()
        self.assertFalse(self.bundle.exists())

    def test_source_and_destination_cannot_overlap(self):
        with self.assertRaisesRegex(p.TransferError,'sobreposição'):p.create(self.root,self.work/'backup')

    def test_collision_does_not_replace_any_data(self):
        source_key=lib.video_id(self.one)
        with closing(sqlite3.connect(self.work/p.DB)) as db,db:
            db.execute('INSERT INTO reviews VALUES (?,?)',(source_key,'Rejeitado'))
        self.make()
        with self.assertRaisesRegex(p.TransferError,'conflito'):self.recover()
        self.assertFalse((self.target/'workspace').exists())

    def test_no_database_yet(self):
        (self.work/p.DB).unlink()
        self.make()
        self.recover()
        with closing(sqlite3.connect(self.target/'workspace'/p.DB)) as db:
            self.assertEqual(db.execute("SELECT value FROM queue_settings WHERE key='paused'").fetchone(),('1',))

    def test_refuses_existing_bundle(self):
        self.make()
        with self.assertRaisesRegex(p.TransferError,'nova pasta'):self.make()

    def test_detects_extra_file(self):
        self.make()
        (self.bundle/'workspace'/'extra').write_text('extra')
        with self.assertRaisesRegex(p.TransferError,'Inventário'):p.inspect(self.bundle)

if __name__=='__main__':unittest.main()
