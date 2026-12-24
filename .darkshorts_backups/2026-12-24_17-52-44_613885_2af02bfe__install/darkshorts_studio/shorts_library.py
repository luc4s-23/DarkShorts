"""Durable deletion records and lightweight, on-demand video thumbnails."""
from contextlib import closing
from pathlib import Path
import hashlib
import os
import re
import sqlite3
import subprocess
import threading
import uuid
from . import maintenance

ID_RE=re.compile(r'[a-f0-9]{64}')
THUMB_LOCK=threading.Lock()
THUMB_SLOTS=threading.BoundedSemaphore(2)

def video_id(path):
    return hashlib.sha256(str(Path(path).resolve()).encode()).hexdigest()

def create_deletion_table(db):
    db.execute("""CREATE TABLE IF NOT EXISTS short_deletions (
        video_id TEXT PRIMARY KEY, path TEXT NOT NULL, run TEXT NOT NULL,
        title TEXT NOT NULL, review TEXT NOT NULL, deleted_at TEXT NOT NULL,
        size_bytes INTEGER NOT NULL)""")

def deletion_records(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='short_deletions'").fetchone():
        return {}
    return {r[0]:dict(zip(('id','path','run','title','review','deleted_at','size_bytes'),r))
            for r in db.execute('SELECT video_id,path,run,title,review,deleted_at,size_bytes FROM short_deletions')}

def read_deletions(work):
    # Do not create the database or a table during a read-only maintenance check.
    try:
        with closing(maintenance.db_readonly(work)) as db:
            return deletion_records(db)
    except (OSError,ValueError,sqlite3.Error):
        return {}

def was_removed(path,records):
    path=Path(path)
    record=records.get(video_id(path))
    # Missing only; a restored/recreated file remains available, not hidden.
    # Refuse to count a broken link or inaccessible file as intentionally removed.
    if not record or record['path']!=str(path.resolve()):return False
    try:path.lstat()
    except FileNotFoundError:return True
    except OSError:return False
    return False

def verified_final(work,row):
    """Re-read manifest from the recorded production; only direct final MP4s."""
    work=Path(work); root=work/'analysis'
    if not isinstance(row.get('run'),str) or Path(row['run']).name!=row['run']:
        raise ValueError('Produção inválida')
    report=maintenance.read_json(maintenance.protected_file(work/'pipeline_runs',work/'pipeline_runs'/row['run']/'pipeline_manifest.json'))
    for raw in report.get('final_manifests',[]):
        raw=Path(raw)
        if str(raw.resolve())!=row['manifest']:continue
        manifest=maintenance.protected_file(root,raw)
        if manifest.name!='final_manifest.json' or 'finalizados' not in manifest.relative_to(root.resolve()).parts[:-1]:
            raise ValueError('Arquivo fora de uma pasta de vídeos finalizados')
        for v in maintenance.read_json(manifest).get('videos',[]):
            name=v.get('file')
            if v.get('status')!='rendered' or not isinstance(name,str) or name!=row['file']:continue
            if '/' in name or '\\' in name or ':' in name or Path(name).suffix.lower()!='.mp4':
                raise ValueError('Nome de vídeo inválido')
            path=maintenance.protected_file(root,manifest.parent/name)
            if path.parent!=manifest.parent or str(path)!=row['path'] or video_id(path)!=row['id']:
                raise ValueError('Arquivo divergente da produção')
            return path
    raise ValueError('Short final não encontrado na produção')

def cache_folder(work):
    folder=Path(work)/'thumbnails'
    folder.mkdir(exist_ok=True)
    if maintenance.is_link(folder):raise ValueError('Pasta de miniaturas vinculada')
    return folder

def remove_thumbnails(work,key):
    if not ID_RE.fullmatch(key):return
    try:
        folder=Path(work)/'thumbnails'
        if not folder.is_dir() or maintenance.is_link(folder):return
        for path in folder.glob(key+'-*.jpg'):
            if re.fullmatch(key+r'-[a-f0-9]{16}\.jpg',path.name) and not maintenance.is_link(path):
                path.unlink(missing_ok=True)
    except OSError:pass

def thumbnail(work,row):
    """Generate only a small JPEG, no audio or video re-encoding."""
    key=row['id']
    if not ID_RE.fullmatch(key):raise ValueError('Short inválido')
    path=maintenance.protected_file(Path(work)/'analysis',row['path'])
    if video_id(path)!=key:raise ValueError('Vídeo inválido')
    st=path.stat()
    fp=hashlib.sha256(f'{st.st_size}:{st.st_mtime_ns}:poster-v1'.encode()).hexdigest()[:16]
    folder=cache_folder(work);dest=folder/f'{key}-{fp}.jpg'
    def cached():
        try:return not maintenance.is_link(dest) and dest.is_file() and dest.stat().st_size>0
        except OSError:return False
    if cached():return dest
    if not THUMB_SLOTS.acquire(timeout=25):raise ValueError('Miniaturas ocupadas; atualize a galeria')
    temp=folder/f'.thumb-{uuid.uuid4().hex}.jpg'
    try:
        if cached():return dest
        for timestamp in ('1','0'):
            proc=subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-nostdin','-y','-ss',timestamp,'-i',str(path),'-map','0:v:0','-frames:v','1','-an','-vf','scale=360:640:force_original_aspect_ratio=decrease:force_divisible_by=2','-q:v','5','-threads','1',str(temp)],capture_output=True,timeout=20)
            if proc.returncode==0 and temp.is_file() and temp.stat().st_size>0:
                with THUMB_LOCK:
                    current=path.stat()
                    if (st.st_size,st.st_mtime_ns)!=(current.st_size,current.st_mtime_ns):
                        raise ValueError('Vídeo mudou durante a miniatura')
                    if not cached():
                        remove_thumbnails(work,key)
                        os.replace(temp,dest)
                return dest
            temp.unlink(missing_ok=True)
        raise ValueError('Não foi possível gerar miniatura')
    finally:
        temp.unlink(missing_ok=True);THUMB_SLOTS.release()
