"""Resolve project paths independently of cwd."""
import os
from pathlib import Path

def project_root(module_file):
    return Path(module_file).resolve().parents[1]

def configure_tools(root):
    """Use explicitly supplied portable binaries without changing Windows PATH globally."""
    suffix = '.exe' if os.name == 'nt' else ''
    folders = []
    ff = root/'tools'/'ffmpeg'/'bin'
    if all((ff/(name+suffix)).is_file() for name in ('ffmpeg','ffprobe')):
        folders.append(ff)
    tt = root/'tools'/'tesseract'
    if (tt/('tesseract'+suffix)).is_file():
        folders.append(tt)
    if folders:
        os.environ['PATH'] = os.pathsep.join([*map(str, folders), os.environ.get('PATH','')])
