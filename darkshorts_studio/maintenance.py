"""Read-only health and timing reports, plus a light SQLite/assets backup."""
from contextlib import closing
from datetime import datetime
from pathlib import Path
from shutil import disk_usage, which
import hashlib
import json
import math
import os
import platform
import re
import sqlite3
import stat
import sys
import tempfile
import time
import zipfile
from . import __version__

ASSET_RE = re.compile(r'[a-f0-9]{32}\.(?:png|jpg|jpeg|ttf|otf)', re.I)
GIB = 1024**3
STORAGE_BUCKETS = {'input':'Entradas e gameplays','analysis':'Análises e vídeos produzidos',
                   'pipeline_runs':'Relatórios de produção','exports':'Exportações',
                   'visual_assets':'Fontes e imagens','thumbnails':'Miniaturas','reviews.sqlite3':'Banco de dados'}
ISSUE_LIMIT=60


def clock():
    return datetime.now().isoformat(timespec='seconds')


def elapsed(start):
    return round(max(0, time.perf_counter()-start), 3)


def read_json(path):
    data=json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(data,dict):
        raise ValueError('JSON deve ser um objeto')
    return data


def is_link(path):
    """Skip symlinks and Windows junctions/reparse points."""
    st=path.lstat()
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st,'st_file_attributes',0)&getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',0x400))


def protected_file(root,path):
    root=Path(root)
    if is_link(root):raise ValueError('Pasta vinculada')
    root=root.resolve()
    p=Path(path).resolve()
    relative=p.relative_to(root)
    # Refuse resolved target paths that traveled through links/junctions.
    lexical=Path(os.path.abspath(path))
    lexical.relative_to(root)
    if lexical!=p or p==root:raise ValueError('Caminho vinculado ou fora da área prevista')
    cursor=root
    for part in relative.parts:
        cursor=cursor/part
        if is_link(cursor):raise ValueError('Caminho vinculado')
    if not p.is_file():raise ValueError('Arquivo ausente')
    return p


def storage_breakdown(work):
    """Count regular files only; never follow links or junctions."""
    work=Path(work).resolve()
    by={k:{'label':v,'bytes':0,'files':0} for k,v in STORAGE_BUCKETS.items()}
    by['other']={'label':'Outros arquivos do workspace','bytes':0,'files':0}
    skipped=errors=0
    stack=[work]
    while stack:
        folder=stack.pop()
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    try:
                        path=Path(entry.path)
                        if is_link(path):
                            skipped+=1
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(path)
                        elif entry.is_file(follow_symlinks=False):
                            key=path.relative_to(work).parts[0]
                            b=by.get(key,by['other'])
                            b['bytes']+=entry.stat(follow_symlinks=False).st_size
                            b['files']+=1
                    except OSError:
                        errors+=1
        except OSError:
            errors+=1
    disk=disk_usage(work)
    free=disk.free
    return {'total_bytes':disk.total,'free_bytes':free,'used_workspace_bytes':sum(x['bytes'] for x in by.values()),
            'buckets':list(by.values()),'skipped_links':skipped,'scan_errors':errors,
            'level':'critical' if free<2*GIB else 'warning' if free<10*GIB or free/disk.total<.1 else 'ok'}


def db_readonly(work):
    db=protected_file(work,Path(work)/'reviews.sqlite3')
    return sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=10)


def database_check(work):
    try:
        with closing(db_readonly(work)) as con:
            errors=[row[0] for row in con.execute('PRAGMA quick_check') if row[0]!='ok']
            return {'status':'error' if errors else 'ok','detail':'; '.join(errors)[:500] if errors else 'SQLite quick_check: OK'}
    except (OSError,ValueError,sqlite3.Error) as e:
        return {'status':'warning' if not (Path(work)/'reviews.sqlite3').exists() else 'error',
                'detail':str(e)[:500]}


def runtime_check():
    tools=[]
    for name,required in [('ffmpeg',True),('ffprobe',True),('tesseract',False)]:
        path=which(name)
        if name=='tesseract' and not path:
            try:
                from darkshorts.media import find_tesseract
                path=find_tesseract()
            except (ImportError,AttributeError,OSError):pass
        tools.append({'name':name,'found':bool(path),'required':required})
    try:
        import PIL
        tools.append({'name':'Pillow','found':True,'required':True})
    except ImportError:
        tools.append({'name':'Pillow','found':False,'required':True})
    return {'os':platform.system(),'python':platform.python_version(),'logical_cpus':os.cpu_count(),'tools':tools}


def valid_elapsed(value):
    try:return type(value) in (int,float) and math.isfinite(value) and value>=0
    except OverflowError:return False


def audit(work):
    """Only check durable output manifests/files, not removable analysis caches."""
    work=Path(work).resolve()
    from . import shorts_library
    deleted=shorts_library.read_deletions(work)
    issues=[]; issue_count=0
    counts={'runs':0,'final_videos':0,'readable_finals':0,'deleted_finals':0,'export_lots':0,'export_items':0,'complete_exports':0,'invalid_manifests':0}
    recent=[];timed_total=0;legacy_total=0
    def issue(kind,where,reason):
        nonlocal issue_count
        issue_count+=1
        if len(issues)<ISSUE_LIMIT:
            issues.append({'kind':kind,'location':str(where),'reason':str(reason)[:240]})
    for path in sorted((work/'pipeline_runs').glob('*/pipeline_manifest.json'),reverse=True):
        counts['runs']+=1
        try:
            report=read_json(protected_file(work/'pipeline_runs',path))
            manifests=report.get('final_manifests',[])
            if not isinstance(manifests,list):raise ValueError('Lista de resultados inválida')
        except (OSError,ValueError,TypeError,KeyError) as e:
            counts['invalid_manifests']+=1;issue('Produção',path.parent.name,e);continue
        status=report.get('status')
        # An active production can still be writing results. Inspect only its
        # completed manifest list; don't treat no results as missing.
        if status=='completed' and not manifests:
            issue('Produção',path.parent.name,'Produção concluída sem manifesto final')
        if status not in ('running','cancelling'):
            if valid_elapsed(report.get('elapsed_seconds')):
                timed_total+=1
                if len(recent)<20:
                    stages={}
                    entries=report.get('stages',[])
                    for stage in entries if isinstance(entries,list) else []:
                        if isinstance(stage,dict) and valid_elapsed(stage.get('elapsed_seconds')):
                            name=str(stage.get('module','etapa'))[:60]
                            stages[name]=round(stages.get(name,0)+stage['elapsed_seconds'],3)
                    recent.append({'run':path.parent.name,'video':Path(str(report.get('video',''))).name,
                                   'status':status,'elapsed_seconds':report['elapsed_seconds'],'stages':stages,
                                   'encoder':report.get('encoder_preference','auto')})
            else:legacy_total+=1
        for manifest_path in manifests:
            try:
                final=protected_file(work/'analysis',Path(manifest_path))
                data=read_json(final)
                videos=data['videos']
                if not isinstance(videos,list):raise ValueError('Lista de vídeos inválida')
            except (OSError,ValueError,KeyError,TypeError) as e:
                counts['invalid_manifests']+=1;issue('Manifesto final',path.parent.name,e);continue
            for video in videos:
                if not isinstance(video,dict):issue('Vídeo final',path.parent.name,'Registro inválido');continue
                if video.get('status')!='rendered':continue
                counts['final_videos']+=1
                try:
                    candidate=final.parent/video['file']
                    if candidate.parent==final.parent and shorts_library.was_removed(candidate,deleted):
                        counts['deleted_finals']+=1;continue
                    p=protected_file(final.parent,candidate)
                    if p.parent!=final.parent or p.suffix.lower()!='.mp4' or p.stat().st_size<=0:
                        raise ValueError('MP4 final ausente, vazio ou inválido')
                    counts['readable_finals']+=1
                except (OSError,ValueError,KeyError,TypeError) as e:
                    issue('Vídeo final',path.parent.name,e)
    for path in sorted((work/'exports').glob('*/export_manifest.json'),reverse=True):
        if path.parent.name.startswith('.'):continue
        counts['export_lots']+=1
        try:
            m=protected_file(work/'exports',path)
            data=read_json(m)
            items=data['items']
            if data.get('package')!=m.parent.name or not isinstance(items,list):raise ValueError('Manifesto inválido')
        except (OSError,ValueError,KeyError,TypeError) as e:
            counts['invalid_manifests']+=1;issue('Lote',path.parent.name,e);continue
        for item in items:
            counts['export_items']+=1
            try:
                mp4=protected_file(m.parent,m.parent/item['video_file'])
                txt=protected_file(m.parent,m.parent/item['text_file'])
                if mp4.parent!=m.parent or txt.parent!=m.parent or mp4.suffix.lower()!='.mp4' or txt.suffix.lower()!='.txt':
                    raise ValueError('Arquivos de exportação inválidos')
                if mp4.stat().st_size!=item['size_bytes'] or mp4.stat().st_size<=0 or txt.stat().st_size<=0:
                    raise ValueError('Arquivo de exportação vazio ou tamanho divergente')
                counts['complete_exports']+=1
            except (OSError,ValueError,KeyError,TypeError) as e:
                issue('Exportação',path.parent.name,e)
    return {'counts':counts,'issues':issues,'issue_count':issue_count,'recent':recent,
            'timed_runs':timed_total,'legacy_runs':legacy_total}


def health(work):
    work=Path(work)
    return {'version':__version__,'checked_at':clock(),'runtime':runtime_check(),
            'database':database_check(work),'storage':storage_breakdown(work),'audit':audit(work)}


def sha256_file(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024**2),b''):h.update(block)
    return h.hexdigest()


def make_settings_backup(work,destination):
    """Copy a consistent SQLite snapshot and immutable visual assets to ZIP.
    No video files or arbitrary project files are included.
    """
    work=Path(work).resolve()
    destination=Path(destination)
    # Caller uses a new, disposable directory. Do not overwrite an archive.
    if destination.exists():raise ValueError('Arquivo de backup já existe')
    sources=[]
    asset_dir=work/'visual_assets'
    if asset_dir.exists():
        if is_link(asset_dir):raise ValueError('Pasta de recursos visuais vinculada')
        for p in sorted(asset_dir.iterdir()):
            if ASSET_RE.fullmatch(p.name) and p.is_file():
                sources.append((protected_file(asset_dir,p),'visual_assets/'+p.name))
    db=protected_file(work,work/'reviews.sqlite3')
    total=db.stat().st_size+sum(p.stat().st_size for p,_ in sources)
    if disk_usage(destination.parent).free<2*db.stat().st_size+total+10*1024**2:
        raise ValueError('Espaço insuficiente para preparar backup temporário')
    try:
        with tempfile.TemporaryDirectory(prefix='snapshot-',dir=destination.parent) as td:
            snap=Path(td)/'reviews.sqlite3'
            started=time.monotonic()
            def progress(status,remaining,page_count):
                if time.monotonic()-started>30:raise TimeoutError('Tempo excedido ao copiar SQLite')
            with closing(db_readonly(work)) as src,closing(sqlite3.connect(snap)) as target:
                src.backup(target,pages=256,progress=progress,sleep=.05)
                if target.execute('PRAGMA quick_check').fetchall()!=[('ok',)]:
                    raise ValueError('A cópia do banco de dados não passou na verificação')
            files=[(snap,'reviews.sqlite3'),*sources]
            records=[]
            with zipfile.ZipFile(destination,'x',compression=zipfile.ZIP_STORED,allowZip64=True) as archive:
                for path,name in files:
                    size=path.stat().st_size
                    digest=sha256_file(path)
                    archive.write(path,arcname=name,compress_type=zipfile.ZIP_DEFLATED if name=='reviews.sqlite3' else zipfile.ZIP_STORED)
                    records.append({'file':name,'bytes':size,'sha256':digest})
                metadata={'format':'darkshorts-settings-backup','version':1,'studio_version':__version__,
                          'created_at':clock(),'files':records,
                          'scope':'SQLite e recursos visuais; sem gameplays, Shorts e manifestos externos',
                          'restore_note':'Para recuperar no mesmo projeto, feche o painel e preserve uma cópia do banco e dos recursos atuais. Não é migração de caminhos.'}
                archive.writestr('backup_manifest.json',json.dumps(metadata,ensure_ascii=False,indent=2))
            with zipfile.ZipFile(destination) as z:
                for record in records:
                    digest=hashlib.sha256()
                    with z.open(record['file']) as f:
                        for block in iter(lambda:f.read(1024**2),b''):digest.update(block)
                    if digest.hexdigest()!=record['sha256'] or z.getinfo(record['file']).file_size!=record['bytes']:
                        raise ValueError('Arquivo mudou durante o backup; tente novamente')
            return metadata
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
