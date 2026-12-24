"""DarkShorts Windows installer/updater. Standard library; no admin operations."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import uuid

HERE = Path(__file__).resolve().parent
PAYLOAD = HERE / 'payload'
MANIFEST = HERE / 'payload_manifest.json'
VERSION = '1.6'
REPLACE = ('darkshorts_studio', 'tests_studio', 'INICIAR_DARKSHORTS.bat',
           'TESTAR_DARKSHORTS.bat', 'LEIA-ME_V1.6.md', 'PORTABILIDADE_DARKSHORTS.bat', 'requirements_studio.txt')
MISSING_ONLY = ('darkshorts/__init__.py', 'darkshorts/media.py', 'voice_engine.py')
MANAGED = REPLACE + MISSING_ONLY
BACKUPS = '.darkshorts_backups'


class SetupError(RuntimeError):
    pass


def is_link(path: Path) -> bool:
    """Reject symlinks and Windows junctions/reparse points for managed paths."""
    try:
        st = path.lstat()
        return path.is_symlink() or bool(getattr(st, 'st_file_attributes', 0) &
                                         getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400))
    except FileNotFoundError:
        return False


def safe(target: Path, relative: str) -> Path:
    current = target
    for part in Path(relative).parts:
        if part in ('.', '..') or Path(part).is_absolute():
            raise SetupError('Caminho inválido: ' + relative)
        current = current / part
        if is_link(current):
            raise SetupError('Não alterarei um link simbólico/junção: ' + str(current))
    return current


def hash_file(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest() if hasattr(hashlib, 'file_digest') else hashlib.sha256(stream.read()).hexdigest()


def validate_payload():
    data = json.loads(MANIFEST.read_text(encoding='utf-8'))
    if data.get('version') != VERSION or not isinstance(data.get('files'), dict):
        raise SetupError('Manifesto do pacote inválido.')
    files = {}
    for item in MANAGED:
        path = safe(PAYLOAD, item)
        if not path.exists():
            raise SetupError('Arquivo ausente no pacote: ' + item)
        if path.is_dir():
            for p in path.rglob('*'):
                if is_link(p):
                    raise SetupError('Link não permitido no pacote: ' + str(p))
                if p.is_file():
                    files[p.relative_to(PAYLOAD).as_posix()] = p
        else:
            files[item] = path
    if files.keys() != data['files'].keys():
        raise SetupError('Conteúdo diferente do manifesto. Extraia novamente o ZIP oficial da conversa.')
    for relative, path in files.items():
        if hash_file(path) != data['files'][relative]:
            raise SetupError('Falha de integridade: ' + relative)
    return len(files)


def stamp():
    return datetime.now().strftime('%Y-%m-%d_%H-%M-%S_%f') + '_' + uuid.uuid4().hex[:8]


def write_json(path, data):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(tmp, path)


def remove_installed(path):
    # Used only for a newly installed, managed entry during a failed update.
    if is_link(path):
        raise SetupError('Link inesperado durante a reversão: ' + str(path))
    if path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def copy_entry(source, dest):
    if is_link(source):
        raise SetupError('Link inesperado em ' + str(source))
    dest.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        # Source package is verified; rollback backups may contain bytecode.
        for p in source.rglob('*'):
            if is_link(p):
                raise SetupError('Link inesperado em ' + str(p))
        shutil.copytree(source, dest, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    else:
        shutil.copy2(source, dest)


@contextmanager
def exclusive(target):
    """Reserve the panel's loopback port while updating; serialize installers."""
    target.mkdir(parents=True, exist_ok=True)
    lock = safe(target, '.darkshorts_setup.lock')
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    fd = None
    try:
        if os.name == 'nt':
            server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            server.bind(('127.0.0.1', 8765))
            server.listen(1)
        except OSError as exc:
            raise SetupError('Porta 8765 ocupada. Feche o painel e todas as produções antes de atualizar.') from exc
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError as exc:
            raise SetupError('Outro instalador está ativo ou ficou um bloqueio após falha. Confira antes de remover .darkshorts_setup.lock.') from exc
        os.write(fd, str(os.getpid()).encode())
        yield
    finally:
        if fd is not None:
            os.close(fd)
            lock.unlink(missing_ok=True)
        server.close()


def apply_entries(target: Path, source: Path, entries, *, action='install', check=None):
    """Stage then replace managed entries. Recover on ordinary errors; keep backup."""
    entries = tuple(entries)
    if not entries or len(entries) != len(set(entries)) or any(x not in MANAGED for x in entries):
        raise SetupError('Operação inválida.')
    for relative in entries:
        safe(target, relative)
        safe(source, relative)
    backup_root = safe(target, BACKUPS)
    backup_root.mkdir(exist_ok=True)
    backup = backup_root / (stamp() + '__' + action)
    backup.mkdir()
    journal = backup / 'transaction.json'
    data = {'action': action, 'release': VERSION, 'state': 'staging', 'entries': []}
    write_json(journal, data)
    with tempfile.TemporaryDirectory(prefix='.ds_stage_', dir=target) as tmp:
        stage = Path(tmp)
        attempted = []
        try:
            for relative in entries:
                copy_entry(safe(source, relative), stage / relative)
            data['entries'] = [{'path': e, 'had_old': safe(target, e).exists()} for e in entries]
            data['state'] = 'applying'
            write_json(journal, data)
            for record in data['entries']:
                relative = record['path']
                dest = safe(target, relative)
                old = backup / relative
                attempted.append(record)
                if record['had_old']:
                    old.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(dest, old)
                dest.parent.mkdir(parents=True, exist_ok=True)
                os.replace(stage / relative, dest)
            if check is not None:
                check()
            data['state'] = 'complete'
            write_json(journal, data)
        except BaseException:
            errors = []
            for record in reversed(attempted):
                relative = record['path']
                dest, old = target / relative, backup / relative
                try:
                    if old.exists():
                        remove_installed(dest)
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        os.replace(old, dest)
                    elif not record['had_old'] and not (stage / relative).exists():
                        remove_installed(dest)
                except Exception as exc:
                    errors.append(f'{relative}: {exc}')
            data.update(state='recovery_required' if errors else 'rolled_back', errors=errors)
            write_json(journal, data)
            if errors:
                raise SetupError('Falha na reversão. NÃO inicie o painel. Consulte: ' + str(backup))
            raise
    return backup


def planned_entries(target):
    # Missing-only policy is deliberate: the user validated their existing modules.
    return REPLACE + tuple(x for x in MISSING_ONLY if not safe(target, x).exists())


def restore_candidate(target):
    folder = safe(target, BACKUPS)
    if not folder.is_dir():
        raise SetupError('Nenhuma versão anterior encontrada.')
    for backup in sorted(folder.iterdir(), reverse=True):
        if not backup.is_dir() or is_link(backup):
            continue
        try:
            data = json.loads((backup / 'transaction.json').read_text(encoding='utf-8'))
            if data.get('state') != 'complete':
                continue
            entries = [x['path'] for x in data['entries'] if x['had_old'] and x['path'] in REPLACE]
            if 'darkshorts_studio' in entries and (backup / 'darkshorts_studio').is_dir():
                if all(safe(backup, x).exists() for x in entries):
                    return backup, entries
        except (OSError, ValueError, KeyError, TypeError):
            continue
    raise SetupError('Nenhuma versão anterior completa encontrada (uma instalação nova não tem versão anterior).')


def ask(question, yes=False):
    if yes:
        return True
    return input(question + ' [s/N] ').strip().lower() in ('s', 'sim')


def default_target():
    for folder in (HERE, HERE.parent):
        if (folder / 'darkshorts_studio').is_dir() or (folder / 'workspace').is_dir():
            return folder
    return Path.home() / 'DarkShorts'


def venv_python(target):
    return target / '.venv' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')


def run(args, cwd, check=True, **kw):
    env = {**os.environ, 'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8'}
    return subprocess.run([str(x) for x in args], cwd=cwd, env=env, check=check, **kw)


def venv_ok(python, root):
    if not python.is_file():
        return False
    try:
        result = run([python, '-c',
                      'import sys,os; print(os.path.normcase(os.path.realpath(sys.prefix))); assert sys.version_info >= (3,10)'],
                     root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8', timeout=20)
        return result.stdout.strip() == os.path.normcase(str((root / '.venv').resolve()))
    except (OSError, subprocess.SubprocessError):
        return False


def dependency(python, root, module):
    return run([python, '-c', 'import ' + module], root, check=False,
               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30).returncode == 0


def setup_env(target, *, allow_deps=False, with_voice=False, noninteractive=False):
    python = venv_python(target)
    if not venv_ok(python, target):
        if (target / '.venv').exists():
            raise SetupError('.venv existente inválida ou copiada de outro PC. Feche o painel, renomeie .venv para .venv_antiga e execute o instalador novamente. Nada será apagado.')
        print('Criando ambiente Python local (.venv)...', flush=True)
        run([sys.executable, '-m', 'venv', target / '.venv'], target)
        if not venv_ok(python, target):
            raise SetupError('Não foi possível criar a .venv. Consulte a saída acima.')
    required = []
    if not dependency(python, target, 'PIL'):
        required.append('Pillow>=10.0.0')
    if with_voice and not dependency(python, target, 'edge_tts'):
        required.append('edge-tts')
    if required:
        print('Dependências Python a instalar: ' + ', '.join(required))
        if not allow_deps and (noninteractive or not ask('Autoriza baixar pelo pip? (acesso à internet)')):
            raise SetupError('Dependências ausentes. Instalação de pacotes não autorizada. Execute novamente quando desejar.')
        run([python, '-m', 'pip', 'install', *required], target)
    return python


def check_tools(target):
    # Same explicit local paths as the launched Studio. No permanent PATH edit.
    suffix = '.exe' if os.name == 'nt' else ''
    ff = target / 'tools' / 'ffmpeg' / 'bin'
    tt = target / 'tools' / 'tesseract'
    folders = []
    if all((ff / (name + suffix)).is_file() for name in ('ffmpeg', 'ffprobe')):
        folders.append(ff)
    if (tt / ('tesseract' + suffix)).is_file():
        folders.append(tt)
    if folders:
        os.environ['PATH'] = os.pathsep.join([*map(str, folders), os.environ.get('PATH', '')])
    missing = [x for x in ('ffmpeg', 'ffprobe') if not shutil.which(x)]
    if missing:
        raise SetupError('Ferramentas obrigatórias ausentes no PATH: ' + ', '.join(missing) +
                         '. Instale o FFmpeg e inclua a pasta bin no PATH antes de executar novamente.')
    if not shutil.which('tesseract'):
        print('AVISO: Tesseract não está no PATH. O detector tenta encontrar o local padrão do Windows; sem OCR, a precisão diminui.')


def main(argv=None):
    parser = argparse.ArgumentParser(description='Instalador DarkShorts Studio V' + VERSION)
    parser.add_argument('--target', type=Path, help='Pasta de destino')
    parser.add_argument('--yes', action='store_true', help='Confirma operações no destino; não autoriza downloads')
    parser.add_argument('--install-deps', action='store_true', help='Autoriza pip instalar apenas dependências ausentes')
    parser.add_argument('--with-voice', action='store_true', help='Preparar narração opcional (usa serviço externo)')
    parser.add_argument('--rollback', action='store_true', help='Restaurar o backup de código mais recente')
    args = parser.parse_args(argv)
    print('\nDarkShorts Studio V' + VERSION + ' — ' + ('Restaurar código' if args.rollback else 'Instalar / atualizar'))
    try:
        if sys.version_info < (3, 10):
            raise SetupError('Python 3.10 ou superior é necessário.')
        target = args.target
        if target is None:
            default = default_target()
            target = Path(input(f'Pasta do DarkShorts [{default}]: ').strip().strip('"') or default)
        target = target.expanduser().resolve()
        if target == PAYLOAD or PAYLOAD in target.parents:
            raise SetupError('Escolha uma pasta fora do payload.')
        if target == Path(target.anchor):
            raise SetupError('Escolha uma pasta específica, não a raiz do disco.')
        print('Destino: ' + str(target))
        if args.rollback:
            if not target.is_dir():
                raise SetupError('Pasta de instalação não encontrada.')
            with exclusive(target):
                source, entries = restore_candidate(target)
                print('Backup escolhido: ' + str(source))
                if not ask('Restaurar os arquivos de código, preservando workspace e .venv?', args.yes):
                    print('Cancelado.'); return 0
                backup = apply_entries(target, source, entries, action='restore')
                print('Versão anterior restaurada. A versão substituída foi guardada em: ' + str(backup))
            return 0
        count = validate_payload()
        check_tools(target)
        print(f'Pacote íntegro: {count} arquivos.')
        if not ask('Instalar/atualizar? Feche o painel e todas as produções antes de continuar.', args.yes):
            print('Cancelado.'); return 0
        with exclusive(target):
            # Check every managed path before creating dependencies or overwriting code.
            for item in MANAGED:
                safe(target, item)
            safe(target, BACKUPS)
            safe(target, '.venv')
            python = setup_env(target, allow_deps=args.install_deps, with_voice=args.with_voice,
                               noninteractive=args.yes)
            entries = planned_entries(target)
            for relative in MISSING_ONLY:
                if relative not in entries:
                    print('Preservado: ' + relative)
            backup = apply_entries(target, PAYLOAD, entries,
                                   check=lambda: run([python, '-m', 'darkshorts_studio', '--doctor'], target))
            print('Instalação concluída. Backup de código: ' + str(backup))
            print('Abra INICIAR_DARKSHORTS.bat na pasta ' + str(target))
        return 0
    except (SetupError, OSError, subprocess.SubprocessError, ValueError, EOFError) as exc:
        print('\nERRO: ' + str(exc), file=sys.stderr)
        print('Nenhum workspace foi alterado pelo instalador. Consulte a mensagem acima.', file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print('\nOperação interrompida. Consulte os registros em .darkshorts_backups.', file=sys.stderr)
        return 130


if __name__ == '__main__':
    raise SystemExit(main())
