"""Installer tests use temporary folders only."""
import contextlib
import json
import os
from pathlib import Path
import shutil
import socket
import tempfile
import unittest
from unittest.mock import patch

import instalador as i

class SetupTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / 'Dark Shorts - novo'
        self.root.mkdir()
        self.source = Path(self.temp.name) / 'fixture'
        shutil.copytree(i.PAYLOAD, self.source)
        (self.root / 'workspace').mkdir()
        (self.root / 'workspace' / 'reviews.sqlite3').write_bytes(b'KEEP DB')
        (self.root / 'workspace' / 'gameplay.mp4').write_bytes(b'KEEP VIDEO')
        (self.root / '.venv').mkdir()
        (self.root / '.venv' / 'keep').write_bytes(b'KEEP ENV')
        (self.root / 'legacy').mkdir()
        (self.root / 'legacy' / 'keep.py').write_bytes(b'KEEP LEGACY')

    def tearDown(self):
        self.temp.cleanup()

    def preserve(self):
        self.assertEqual((self.root/'workspace'/'reviews.sqlite3').read_bytes(),b'KEEP DB')
        self.assertEqual((self.root/'workspace'/'gameplay.mp4').read_bytes(),b'KEEP VIDEO')
        self.assertEqual((self.root/'.venv'/'keep').read_bytes(),b'KEEP ENV')
        self.assertEqual((self.root/'legacy'/'keep.py').read_bytes(),b'KEEP LEGACY')

    def old(self):
        (self.root/'darkshorts_studio').mkdir()
        (self.root/'darkshorts_studio'/'dashboard.py').write_text('OLD',encoding='utf-8')
        (self.root/'darkshorts').mkdir()
        (self.root/'darkshorts'/'media.py').write_text('CUSTOM DETECTOR',encoding='utf-8')
        (self.root/'voice_engine.py').write_text('CUSTOM VOICE',encoding='utf-8')
        (self.root/'INICIAR_DARKSHORTS.bat').write_text('OLD BAT',encoding='utf-8')

    def test_package_integrity(self):
        self.assertGreater(i.validate_payload(),15)

    def test_corrupted_package_rejected(self):
        (self.source/'darkshorts_studio'/'dashboard.py').write_text('bad',encoding='utf-8')
        with patch.object(i,'PAYLOAD',self.source):
            with self.assertRaisesRegex(i.SetupError,'integridade'):
                i.validate_payload()

    def test_new_install_supplies_all_code(self):
        backup=i.apply_entries(self.root,self.source,i.planned_entries(self.root))
        self.assertEqual(json.loads((backup/'transaction.json').read_text())['state'],'complete')
        self.assertTrue((self.root/'darkshorts'/'media.py').is_file())
        self.assertTrue((self.root/'voice_engine.py').is_file())
        self.assertTrue((self.root/'INICIAR_DARKSHORTS.bat').is_file())
        self.preserve()
        with self.assertRaises(i.SetupError):i.restore_candidate(self.root)

    def test_update_keeps_detector_voice_data_and_full_backup(self):
        self.old()
        backup=i.apply_entries(self.root,self.source,i.planned_entries(self.root))
        self.assertEqual((backup/'darkshorts_studio'/'dashboard.py').read_text(),'OLD')
        self.assertEqual((self.root/'darkshorts'/'media.py').read_text(),'CUSTOM DETECTOR')
        self.assertEqual((self.root/'voice_engine.py').read_text(),'CUSTOM VOICE')
        self.assertNotEqual((self.root/'darkshorts_studio'/'dashboard.py').read_text(),'OLD')
        self.preserve()

    def test_restore_previous_code(self):
        self.old()
        prior=i.apply_entries(self.root,self.source,i.planned_entries(self.root))
        source, entries=i.restore_candidate(self.root)
        self.assertEqual(source,prior)
        new=i.apply_entries(self.root,source,entries,action='restore')
        self.assertEqual((self.root/'darkshorts_studio'/'dashboard.py').read_text(),'OLD')
        self.assertEqual((self.root/'INICIAR_DARKSHORTS.bat').read_text(),'OLD BAT')
        self.assertTrue((new/'darkshorts_studio'/'web'/'app.js').is_file())
        self.assertEqual((self.root/'darkshorts'/'media.py').read_text(),'CUSTOM DETECTOR')
        self.preserve()

    def test_diagnostic_failure_reverts_update(self):
        self.old()
        def fail():raise RuntimeError('doctor failed')
        with self.assertRaisesRegex(RuntimeError,'doctor failed'):
            i.apply_entries(self.root,self.source,i.planned_entries(self.root),check=fail)
        self.assertEqual((self.root/'darkshorts_studio'/'dashboard.py').read_text(),'OLD')
        self.assertEqual((self.root/'INICIAR_DARKSHORTS.bat').read_text(),'OLD BAT')
        self.assertFalse((self.root/'tests_studio').exists())
        self.assertFalse((self.root/'darkshorts'/'__init__.py').exists())
        self.preserve()

    def test_move_failure_reverts_previous_entries(self):
        self.old()
        real=os.replace
        def fail(source,dest):
            if '.ds_stage_' in str(source) and Path(dest).name=='tests_studio':
                raise OSError('simulated file lock')
            return real(source,dest)
        with patch.object(i.os,'replace',side_effect=fail):
            with self.assertRaises(OSError):
                i.apply_entries(self.root,self.source,i.planned_entries(self.root))
        self.assertEqual((self.root/'darkshorts_studio'/'dashboard.py').read_text(),'OLD')
        self.preserve()

    def test_repeated_update_preserves_first_detector(self):
        i.apply_entries(self.root,self.source,i.planned_entries(self.root))
        p=self.root/'darkshorts'/'media.py'
        p.write_text('changed',encoding='utf-8')
        i.apply_entries(self.root,self.source,i.planned_entries(self.root))
        self.assertEqual(p.read_text(),'changed');self.preserve()

    def test_refuses_unmanaged_path(self):
        with self.assertRaises(i.SetupError):
            i.apply_entries(self.root,self.source,['workspace'])
        self.preserve()

    def test_refuses_linked_app_directory(self):
        try:(self.root/'darkshorts_studio').symlink_to(self.source/'darkshorts_studio',target_is_directory=True)
        except OSError:self.skipTest('Links simbólicos indisponíveis')
        with self.assertRaises(i.SetupError):
            i.apply_entries(self.root,self.source,i.planned_entries(self.root))
        self.preserve()

    def test_port_busy_blocks_install(self):
        with socket.socket() as s:
            if os.name=='nt':s.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
            try:s.bind(('127.0.0.1',8765));s.listen(1)
            except OSError:self.skipTest('Porta indisponível para criar fixture')
            with self.assertRaisesRegex(i.SetupError,'8765'):
                with i.exclusive(self.root):self.fail('Porta ocupada')
        self.assertFalse((self.root/'.darkshorts_setup.lock').exists())

    def test_existing_broken_venv_preserved(self):
        with patch.object(i,'venv_ok',return_value=False):
            with self.assertRaisesRegex(i.SetupError,'venv existente inválida'):
                i.setup_env(self.root,noninteractive=True)
        self.preserve()

    def test_missing_pillow_requires_permission(self):
        with patch.object(i,'venv_ok',return_value=True),patch.object(i,'dependency',return_value=False),patch.object(i,'run') as run:
            with self.assertRaisesRegex(i.SetupError,'não autorizada'):
                i.setup_env(self.root,noninteractive=True)
            run.assert_not_called()
        self.preserve()

if __name__=='__main__':
    unittest.main(verbosity=2)
