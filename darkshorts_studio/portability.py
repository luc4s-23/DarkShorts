"""Transferência offline do workspace. Nunca mescla nem substitui dados existentes."""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import shutil
import socket
import sqlite3
import stat
import tempfile
import time

from . import __version__
from .maintenance import is_link
from .paths import project_root

FORMAT = 'darkshorts-portable-workspace'
META = 'transfer_manifest.json'
DB = 'reviews.sqlite3'
SKIP = {'thumbnails', DB+'-wal', DB+'-shm', DB+'-journal'}
JSON_NAMES = {'pipeline_manifest.json','analysis_manifest.json','clips_manifest.json',
              'creative_manifest.json','voice_manifest.json','edits_manifest.json',
              'final_manifest.json','export_manifest.json','ocr_partial.json'}
TOP = {'analysis','input','exports','pipeline_runs','visual_assets','output','editing'}
MARGIN = 16 * 1024**2


class TransferError(ValueError):
    pass


def checked(path):
    path = Path(path).absolute()
    for p in (*reversed(path.parents), path):
        try:
            if is_link(p):
                raise TransferError(f'Link ou junção não permitido: {p}')
        except FileNotFoundError:
            pass
    return path.resolve()


def relative(name):
    if not isinstance(name, str) or not name or '\\' in name or ':' in name:
        raise TransferError(f'Caminho inválido: {name!r}')
    p = PurePosixPath(name)
    if p.is_absolute() or p.as_posix() != name or '..' in p.parts or not p.parts:
        raise TransferError(f'Caminho inválido: {name}')
    for x in p.parts:
        if (x.endswith((' ','.')) or any(ord(c)<32 or c in '<>"|?*' for c in x)
            or x.split(".")[0].rstrip(" ").upper() in {"CON","PRN","AUX","NUL","CONIN$","CONOUT$",*(f"COM{n}" for n in "123456789¹²³"),*(f"LPT{n}" for n in "123456789¹²³")}):
            raise TransferError(f'Nome incompatível com transferência: {name}')
    return p


def scan(root, *, exclude=False):
    """Inventory regular files; do not follow symbolic links or reparse points."""
    if not root.is_dir():
        raise TransferError(f'Pasta ausente: {root}')
    files, seen = {}, set()
    def visit(folder):
        for p in sorted(folder.iterdir()):
            rel = p.relative_to(root).as_posix()
            relative(rel)
            if is_link(p):
                raise TransferError(f'Link ou junção não permitido: {p}')
            if exclude and p.parent == root and p.name in SKIP:
                continue
            if rel.casefold() in seen:
                raise TransferError(f'Nomes conflitantes: {rel}')
            seen.add(rel.casefold())
            mode = p.lstat().st_mode
            if stat.S_ISDIR(mode):
                visit(p)
            elif stat.S_ISREG(mode):
                files[rel] = p
            else:
                raise TransferError(f'Arquivo especial não permitido: {p}')
    visit(root)
    return files


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024**2), b''):
            h.update(block)
    return h.hexdigest()


def copy_verified(src, dst, record=None):
    before = src.stat()
    dst.parent.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha256()
    with src.open('rb') as a, dst.open('xb') as b:
        for block in iter(lambda:a.read(1024**2), b''):
            b.write(block)
            h.update(block)
    after = src.stat()
    result = {'bytes': dst.stat().st_size, 'sha256': h.hexdigest()}
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns) or result['bytes'] != before.st_size:
        raise TransferError(f'Arquivo mudou durante a cópia: {src}')
    if record is not None and result != record:
        raise TransferError(f'Integridade inválida: {src}')
    # Also read back the actual written bytes (external disks may fail).
    if digest(dst) != result['sha256']:
        raise TransferError(f'Falha na leitura da cópia: {dst}')
    shutil.copystat(src, dst)
    return result


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')


def tables(db):
    return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def check_db(db):
    if db.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
        raise TransferError('Banco de dados com falha de integridade.')
    if 'production_queue' in tables(db) and db.execute(
        "SELECT 1 FROM production_queue WHERE status IN ('running','cancelling') LIMIT 1").fetchone():
        raise TransferError('Há produção ativa ou interrompida sem recuperação. Abra o painel, finalize a fila e feche-o antes de transferir.')


def check_reports(work):
    for p in (work/'pipeline_runs').glob('*/pipeline_manifest.json'):
        if read_json(p).get('status') == 'running':
            raise TransferError(f'Produção ainda marcada como ativa: {p.parent.name}')


@contextmanager
def exclusive(root):
    root = checked(root)
    if not root.is_dir():
        raise TransferError('Instalação de destino não encontrada.')
    lock = root/'.darkshorts_setup.lock'
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    fd = None
    try:
        if os.name == 'nt':
            server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            server.bind(('127.0.0.1', 8765))
            server.listen(1)
        except OSError as exc:
            raise TransferError('Feche o painel e todos os processos de produção (porta 8765 ocupada).') from exc
        try:
            fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError as exc:
            raise TransferError('Instalador ou transferência em execução; confira o bloqueio existente.') from exc
        os.write(fd, str(os.getpid()).encode())
        yield
    finally:
        if fd is not None:
            os.close(fd)
            lock.unlink(missing_ok=True)
        server.close()


def check_space(parent, amount):
    if shutil.disk_usage(parent).free < amount + MARGIN:
        raise TransferError('Espaço livre insuficiente para a cópia completa.')


def no_overlap(a, b):
    if a == b or a in b.parents or b in a.parents:
        raise TransferError('Selecione uma pasta externa ao projeto, sem sobreposição.')


def snapshot(src, dst):
    started = time.monotonic()
    def progress(*_):
        if time.monotonic()-started > 60:
            raise TransferError('Tempo excedido ao copiar o banco.')
    with closing(sqlite3.connect(src.as_uri()+'?mode=ro', uri=True, timeout=5)) as a:
        check_db(a)
        with closing(sqlite3.connect(dst)) as b:
            a.backup(b, pages=256, progress=progress, sleep=.05)
            b.execute('PRAGMA journal_mode=DELETE')
            check_db(b)
    return {'bytes':dst.stat().st_size, 'sha256':digest(dst)}


def create(root, destination, progress=print):
    root, destination = checked(root), checked(destination)
    work = checked(root/'workspace')
    no_overlap(root, destination)
    if destination.exists() or not destination.parent.is_dir():
        raise TransferError('Informe uma nova pasta, com pasta pai existente.')
    with exclusive(root):
        files = scan(work, exclude=True)
        check_reports(work)
        if DB in files:
            with closing(sqlite3.connect(files[DB].as_uri()+'?mode=ro',uri=True)) as db:
                check_db(db)
        partial = [x for x in files if any(p.startswith('.partial-') for p in PurePosixPath(x).parts)]
        if partial:
            raise TransferError('Há exportação parcial. Consulte a manutenção antes de criar cópia.')
        check_space(destination.parent, sum(p.stat().st_size for p in files.values()))
        # Stage under destination parent; only a fully completed copy has final name.
        with tempfile.TemporaryDirectory(prefix='.ds-transfer-', dir=destination.parent) as td:
            stage = Path(td)/'bundle'
            data = stage/'workspace'
            data.mkdir(parents=True)
            records = {}
            for i, (name, src) in enumerate(files.items(), 1):
                if i == 1 or i % 100 == 0 or src.suffix.lower() == '.mp4' or i == len(files):
                    progress(f'Cópia {i}/{len(files)}: {name}')
                records[name] = snapshot(src, data/name) if name == DB else copy_verified(src, data/name)
            if set(scan(work, exclude=True)) != set(files):
                raise TransferError('O inventário mudou durante a cópia; feche outros processos.')
            meta = {'format':FORMAT,'version':1,'studio_version':__version__,
                    'created_at':datetime.now().isoformat(timespec='seconds'),
                    'source_workspace':str(work),'files':records}
            write_json(stage/META, meta)
            if destination.exists():
                raise TransferError('A pasta de destino apareceu durante a cópia.')
            stage.rename(destination)
    return meta


def abs_path(s):
    if not isinstance(s,str) or not s:
        return None
    w = PureWindowsPath(s)
    if w.is_absolute():
        return w
    p = PurePosixPath(s)
    return p if p.is_absolute() else None


def validate_bundle(bundle):
    bundle = checked(bundle)
    if set(p.name for p in bundle.iterdir()) != {META, 'workspace'}:
        raise TransferError('A pasta portátil deve conter apenas o manifesto e o workspace.')
    meta = read_json(checked(bundle/META))
    if (meta.get('format') != FORMAT or meta.get('version') != 1 or
            not abs_path(meta.get('source_workspace')) or not isinstance(meta.get('files'),dict)):
        raise TransferError('Formato de transferência não reconhecido.')
    files = scan(checked(bundle/'workspace'))
    records = meta['files']
    for name, r in records.items():
        relative(name)
        if (not isinstance(r,dict) or set(r)!={'bytes','sha256'} or
                type(r['bytes']) is not int or r['bytes']<0 or
                not isinstance(r['sha256'],str) or not re.fullmatch('[a-f0-9]{64}',r['sha256'])):
            raise TransferError(f'Registro inválido: {name}')
        if PurePosixPath(name).parts[0] in SKIP:
            raise TransferError(f'Arquivo temporário não esperado: {name}')
    if set(files) != set(records):
        raise TransferError('Inventário divergente. Arquivos ausentes ou adicionais.')
    return meta, files


def walk_strings(obj):
    if isinstance(obj,str):
        yield obj
    elif isinstance(obj,list):
        for v in obj:
            yield from walk_strings(v)
    elif isinstance(obj,dict):
        for v in obj.values():
            yield from walk_strings(v)


class Mapper:
    def __init__(self, source, destination, files):
        self.roots = {abs_path(source)}
        self.destination = destination
        self.files = {k.casefold(): k for k in files}
        self.ids = {}
        self.unmapped = set()

    def infer(self, value):
        p = abs_path(value)
        if p is None:
            return
        # Recognize historical roots only when a real file with the
        # same workspace-relative name exists in this transfer.
        for i, part in enumerate(p.parts[:-1]):
            if part.casefold() != 'workspace':
                continue
            suffix = PurePosixPath(*p.parts[i+1:]).as_posix()
            if suffix.casefold() in self.files and p.parts[i+1].casefold() in TOP:
                self.roots.add(type(p)(*p.parts[:i+1]))

    def rel(self, value):
        p = abs_path(value)
        if p is None:
            return None
        for root in sorted(self.roots, key=lambda r:len(r.parts), reverse=True):
            if type(p) != type(root):
                continue
            try:
                r = p.relative_to(root)
            except ValueError:
                continue
            suffix = PurePosixPath(*r.parts).as_posix()
            if suffix == '.':
                return ''
            relative(suffix)
            return self.files.get(suffix.casefold(), suffix)
        return None

    def path(self, value):
        r = self.rel(value)
        if r is None:
            p = abs_path(value)
            if p and any(x.casefold()=='workspace' for x in p.parts):
                self.unmapped.add(str(value))
            return value
        return str(self.destination/r)

    def register(self, rel, explicit=None):
        relative(rel)
        new = str(self.destination/rel)
        key = hashlib.sha256(new.encode()).hexdigest()
        old = [hashlib.sha256(str(root.joinpath(*PurePosixPath(rel).parts)).encode()).hexdigest() for root in self.roots]
        if explicit is not None:
            old.append(explicit)
        for x in old:
            if x in self.ids and self.ids[x] != key:
                raise TransferError('Colisão de identificação de Short.')
            self.ids[x] = key
        return key

    def rewrite(self, obj, key=None):
        if isinstance(obj,dict):
            return {k:self.rewrite(v,k) for k,v in obj.items()}
        if isinstance(obj,list):
            return [self.rewrite(v,key) for v in obj]
        if isinstance(obj,str):
            if key in ('video_id','parent_video'):
                return self.ids.get(obj,obj)
            # Text and historical logs are not paths.
            if key in ('title','description','hook','text','hashtags','log','detail','note','reason','status'):
                return obj
            return self.path(obj)
        return obj


def relocate(stage, destination, meta):
    files = scan(stage)
    mapper = Mapper(meta['source_workspace'], destination, files)
    documents = {}
    for name,p in files.items():
        if p.name in JSON_NAMES and PurePosixPath(name).parts[0] in TOP:
            documents[name] = read_json(p)
    for obj in documents.values():
        for value in walk_strings(obj):
            mapper.infer(value)
    dbpath = stage/DB
    orphans = set()
    db = sqlite3.connect(dbpath)
    try:
        ts = tables(db) if db else set()
        if db:
            check_db(db)
            if 'short_deletions' in ts:
                for _,path in db.execute('SELECT video_id,path FROM short_deletions'):
                    mapper.infer(path)
            if 'production_queue' in ts:
                for (args,) in db.execute('SELECT args FROM production_queue'):
                    for value in walk_strings(json.loads(args)):
                        mapper.infer(value)
        for name,obj in documents.items():
            if PurePosixPath(name).name != 'final_manifest.json':
                continue
            for item in obj.get('videos',[]):
                if item.get('status') != 'rendered':
                    continue
                file = item['file']
                r = relative(file)
                if len(r.parts)!=1 or r.suffix.lower()!='.mp4':
                    raise TransferError('Referência de Short final inválida.')
                mapper.register((PurePosixPath(name).parent/r).as_posix())
        # Associate deleted versions even though their MP4 no longer exists.
        if 'short_deletions' in ts:
            for key,path in db.execute('SELECT video_id,path FROM short_deletions'):
                r = mapper.rel(path)
                if r and PurePosixPath(r).parts[0]=='analysis' and PurePosixPath(r).suffix.lower()=='.mp4':
                    mapper.register(r,explicit=key)
        # Some old export IDs can be recovered from a unique run/filename.
        runs = {}
        for name,obj in documents.items():
            if PurePosixPath(name).name != 'pipeline_manifest.json':
                continue
            run = PurePosixPath(name).parent.name
            for val in obj.get('final_manifests',[]):
                r = mapper.rel(val)
                if r not in documents:
                    continue
                for item in documents[r].get('videos',[]):
                    if item.get('status')=='rendered':
                        rel = (PurePosixPath(r).parent/item['file']).as_posix()
                        runs.setdefault((run,item['file']),set()).add(rel)
        for name,obj in documents.items():
            if PurePosixPath(name).name=='export_manifest.json':
                for item in obj.get('items',[]):
                    key = item.get('video_id')
                    matches = runs.get((item.get('source_run'),item.get('source_file')),set())
                    if isinstance(key,str) and re.fullmatch('[a-f0-9]{64}',key) and len(matches)==1:
                        mapper.register(next(iter(matches)),explicit=key)
        if db:
            with db:
                for table,col in [('reviews','id'),('publications','video_id'),
                                  ('publication_drafts','video_id'),('short_deletions','video_id')]:
                    if table not in ts:
                        continue
                    keys = [r[0] for r in db.execute(f'SELECT DISTINCT {col} FROM {table}')]
                    destinations = [mapper.ids.get(k,k) for k in keys]
                    if len(destinations)!=len(set(destinations)):
                        raise TransferError(f'Identidades em conflito na tabela {table}; nenhum dado foi substituído.')
                    for old in keys:
                        new = mapper.ids.get(old)
                        if new is None:
                            orphans.add(old)
                        elif new != old:
                            db.execute(f'UPDATE {table} SET {col}=? WHERE {col}=?',(new,old))
                if 'short_deletions' in ts:
                    for key,path in db.execute('SELECT video_id,path FROM short_deletions').fetchall():
                        db.execute('UPDATE short_deletions SET path=? WHERE video_id=?',(mapper.path(path),key))
                if 'production_queue' in ts:
                    for key,args in db.execute('SELECT id,args FROM production_queue').fetchall():
                        a = json.loads(args)
                        if not isinstance(a,list):
                            raise TransferError('Argumentos da fila inválidos.')
                        for i,v in enumerate(a[:-1]):
                            if v in ('--video','--manifest'):
                                a[i+1] = mapper.path(a[i+1])
                        db.execute('UPDATE production_queue SET args=? WHERE id=?',(json.dumps(a,ensure_ascii=False),key))
                db.execute('CREATE TABLE IF NOT EXISTS queue_settings (key TEXT PRIMARY KEY,value TEXT NOT NULL)')
                db.execute("INSERT OR REPLACE INTO queue_settings VALUES ('paused','1')")
                db.execute('CREATE TABLE IF NOT EXISTS storage_settings (key TEXT PRIMARY KEY,value TEXT NOT NULL)')
                db.execute("INSERT OR REPLACE INTO storage_settings VALUES ('auto_cleanup','0')")
            check_db(db)
    finally:
        if db:
            db.close()
    changed = 0
    for name,obj in documents.items():
        updated = mapper.rewrite(obj)
        if updated != obj:
            p = stage/name
            old = p.stat()
            write_json(p,updated)
            os.utime(p,ns=(old.st_atime_ns,old.st_mtime_ns))
            changed += 1
    return {'manifestos_atualizados':changed,'ids_mapeados':len(mapper.ids),
            'raizes_reconhecidas':sorted(map(str,mapper.roots)),
            'ids_historicos_sem_correspondencia':len(orphans),
            'referencias_nao_mapeadas':sorted(mapper.unmapped),
            'fila_pausada':True,'auto_clean_desativado':True}


def restore(root, bundle, progress=print):
    root, bundle = checked(root), checked(bundle)
    no_overlap(root,bundle)
    work = checked(root/'workspace')
    with exclusive(root):
        if work.exists() and (not work.is_dir() or any(work.iterdir())):
            raise TransferError('O workspace de destino não está vazio. Use instalação separada. Não haverá mesclagem.')
        meta, files = validate_bundle(bundle)
        check_space(root, sum(r['bytes'] for r in meta['files'].values()))
        with tempfile.TemporaryDirectory(prefix='.ds-restore-',dir=root) as td:
            stage = Path(td)/'workspace'
            stage.mkdir()
            for i,(name,src) in enumerate(files.items(),1):
                if i==1 or i%100==0 or src.suffix.lower()=='.mp4' or i==len(files):
                    progress(f'Verificação e cópia {i}/{len(files)}: {name}')
                copy_verified(src,stage/name,meta['files'][name])
            check_reports(stage)
            result = relocate(stage,work,meta)
            report=stage/'relatorio_transferencia.json'
            if report.exists():
                report=stage/('relatorio_transferencia_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f')+'.json')
            write_json(report,result)
            if work.exists():
                work.rmdir()  # only an empty directory can be removed
            try:
                stage.rename(work)
            except BaseException:
                if not work.exists():
                    work.mkdir()
                raise
    return result


def inspect(bundle):
    meta, files = validate_bundle(bundle)
    for name,path in files.items():
        r=meta['files'][name]
        if path.stat().st_size!=r['bytes'] or digest(path)!=r['sha256']:
            raise TransferError(f'Integridade inválida: {name}')
    return {'arquivos':len(files),'bytes':sum(r['bytes'] for r in meta['files'].values()),
            'origem':meta['source_workspace'],'criado':meta.get('created_at')}


def main(argv=None):
    parser=argparse.ArgumentParser(description='DarkShorts — backup completo e portabilidade offline')
    parser.add_argument('action',choices=('create','inspect','restore'),nargs='?')
    parser.add_argument('folder',type=Path,nargs='?')
    args=parser.parse_args(argv)
    root=project_root(__file__)
    try:
        if args.action is None:
            print('Feche o painel e todos os processos DarkShorts antes de continuar.\n'
                  '1. Criar cópia portátil completa\n2. Verificar integridade de uma cópia\n'
                  '3. Restaurar em uma instalação sem dados\n0. Sair')
            choice=input('Escolha: ').strip()
            if choice=='0':return 0
            args.action={'1':'create','2':'inspect','3':'restore'}.get(choice)
            if args.action is None:raise TransferError('Opção inválida.')
            args.folder=Path(input('Caminho completo da pasta portátil: ').strip().strip('"'))
        if args.folder is None:raise TransferError('Informe a pasta portátil.')
        if args.action=='create':
            result=create(root,args.folder)
            print(f'Cópia concluída: {len(result["files"])} arquivos. Origem preservada.')
        elif args.action=='inspect':
            print(json.dumps(inspect(args.folder),ensure_ascii=False,indent=2))
        else:
            print('Destino:',root/'workspace')
            if input('Restaurar somente se o workspace estiver vazio? [s/N] ').strip().lower() not in ('s','sim'):return 0
            result=restore(root,args.folder)
            print(json.dumps(result,ensure_ascii=False,indent=2))
            print('Restauração concluída. Abra o painel e confira a manutenção antes de retomar a fila.')
        return 0
    except (OSError,ValueError,TypeError,KeyError,sqlite3.Error) as exc:
        print('Operação não concluída:',exc)
        return 1
    except KeyboardInterrupt:
        print('\nOperação interrompida.')
        return 1


if __name__=='__main__':
    raise SystemExit(main())
