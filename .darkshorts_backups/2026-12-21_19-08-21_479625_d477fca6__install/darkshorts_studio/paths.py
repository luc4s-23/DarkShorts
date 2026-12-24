"""Resolve project paths independently of cwd."""
from pathlib import Path

def project_root(module_file):
    return Path(module_file).resolve().parents[1]
