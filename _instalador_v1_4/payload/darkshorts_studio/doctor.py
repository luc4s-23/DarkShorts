"""Local diagnostic: read-only, no downloads, no GPU probing."""
import importlib
import importlib.util
import shutil
import sys
from .paths import project_root
from . import __version__

def main():
    root = project_root(__file__)
    print(f'DarkShorts Studio V{__version__}\nPasta: {root}\nPython: {sys.version.split()[0]} ({sys.executable})')
    errors = []
    def check(name, ok, detail='', optional=False):
        print(f'{"OK" if ok else "AVISO" if optional else "FALTA"} - {name}' + (f': {detail}' if detail else ''))
        if not ok and not optional:
            errors.append(name)
    for command in ('ffmpeg','ffprobe','tesseract'):
        path = shutil.which(command)
        if command == 'tesseract' and not path:
            try:
                from darkshorts.media import find_tesseract
                path = find_tesseract()
            except (ImportError,AttributeError,OSError):
                pass
        check(command, bool(path), str(path or 'não localizado'), optional=command=='tesseract')
    try:
        import PIL
        check('Pillow',True,PIL.__version__)
    except ImportError:
        check('Pillow',False,'Instale na .venv a partir de requirements.txt')
    detector = root/'darkshorts'/'media.py'
    try:
        if not detector.is_file():
            raise ImportError('darkshorts/media.py não localizado')
        m = importlib.import_module('darkshorts.media')
        check('Detector',callable(getattr(m,'analyze_gameplay',None)),str(detector))
    except Exception as exc:
        check('Detector',False,str(exc))
    check('Narração',(root/'voice_engine.py').is_file() and importlib.util.find_spec('edge_tts') is not None,'voice_engine.py e edge-tts (opcionais)',optional=True)
    for filename in ('index.html','styles.css','app.js'):
        check('Interface '+filename,(root/'darkshorts_studio'/'web'/filename).is_file())
    for module in ('pipeline','clip_selector','editor','composer','creative','encoder','quality','detector'):
        try:
            importlib.import_module('darkshorts_studio.'+module)
            check(module,True)
        except Exception as exc:
            check(module,False,str(exc))
    print('Diagnóstico: '+('há dependências obrigatórias faltando.' if errors else 'dependências obrigatórias encontradas.'))
    return 1 if errors else 0
