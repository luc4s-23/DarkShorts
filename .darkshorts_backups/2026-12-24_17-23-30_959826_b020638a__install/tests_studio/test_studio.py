"""Validate packaging and launch paths without opening the real workspace."""
import subprocess
import sys
import tempfile
import unittest
import shutil
from pathlib import Path
from darkshorts_studio import dashboard as d, __version__

ROOT = Path(__file__).resolve().parents[1]

class StudioPackagingTest(unittest.TestCase):
    def test_page_assembled(self):
        self.assertEqual(__version__, '1.5.1')
        self.assertIn('V1.5.1', d.PAGE)
        self.assertIn('TOKEN_VALUE', d.PAGE)
        self.assertNotIn('__DS_STYLES__', d.PAGE)
        self.assertNotIn('__DS_SCRIPT__', d.PAGE)
        self.assertIn('trim_mode', d.PAGE)

    def test_cli_help(self):
        result = subprocess.run([sys.executable, '-X', 'utf8', '-m', 'darkshorts_studio', '--help'], cwd=ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace',timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('--doctor', result.stdout)

    def test_diagnostic_missing_detector_is_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(ROOT/'darkshorts_studio',root/'darkshorts_studio',ignore=shutil.ignore_patterns('__pycache__'))
            cmd=[sys.executable,'-X','utf8','-m','darkshorts_studio','--doctor']
            result=subprocess.run(cmd,cwd=root,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=30)
            self.assertEqual(result.returncode,1,result.stdout)
            self.assertIn('FALTA - Detector',result.stdout)
            self.assertFalse((root/'workspace').exists())
            self.assertFalse((root/'darkshorts').exists())

    def test_diagnostic_existing_detector_is_not_rewritten(self):
        if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
            self.skipTest('FFmpeg ausente')
        try: import PIL
        except ImportError: self.skipTest('Pillow ausente')
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            shutil.copytree(ROOT/'darkshorts_studio',root/'darkshorts_studio',ignore=shutil.ignore_patterns('__pycache__'))
            (root/'darkshorts').mkdir()
            (root/'darkshorts'/'__init__.py').touch()
            file=root/'darkshorts'/'media.py'
            original=b'def analyze_gameplay(video): return None\n'
            file.write_bytes(original)
            result=subprocess.run([sys.executable,'-X','utf8','-m','darkshorts_studio','--doctor'],cwd=root,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=30)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertEqual(file.read_bytes(),original)
            self.assertFalse((root/'workspace').exists())
