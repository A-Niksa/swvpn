import importlib.util
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'libexec'))
from swvpn_config import load, validate
spec = importlib.util.spec_from_file_location('installer', ROOT / 'install.py')
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class ConfigTests(unittest.TestCase):
    def test_example_cannot_connect_until_replaced(self):
        values = load(ROOT / '.env.example')
        with self.assertRaises(ValueError):
            validate(values, '76')

    def test_values_are_literal_and_shell_output_does_not_execute(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / '.env'
            marker = Path(td) / 'executed'
            path.write_text(f'NETWORK_SERVICE="$(touch {marker})"\n')
            output = subprocess.check_output([sys.executable, str(ROOT / 'libexec/swvpn_config.py'), 'shell', str(path)], text=True)
            subprocess.run(['/bin/bash', '-c', output + '\nprintf %s "$NETWORK_SERVICE"'], check=True, capture_output=True)
            self.assertFalse(marker.exists())
            self.assertEqual(load(path)['NETWORK_SERVICE'], f'$(touch {marker})')

    def test_unsupported_keys_and_invalid_alias_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / '.env'
            for text in ['API_KEY=example', 'WORK_SSH_HOST=-oProxyCommand=example', 'HEALTHCHECK_INTERVAL=0']:
                path.write_text(text)
                with self.subTest(text=text), self.assertRaises(ValueError):
                    load(path)


class InstallerTests(unittest.TestCase):
    def setUp(self):
        # Never let tests pick up a developer's private .env or connect with it.
        fixture = tempfile.TemporaryDirectory()
        self.addCleanup(fixture.cleanup)
        root = Path(fixture.name)
        for name in ('bin', 'libexec', '.env.example'):
            (root / name).symlink_to(ROOT / name)
        patched = patch.object(installer, 'ROOT', root)
        patched.start()
        self.addCleanup(patched.stop)

    def test_staged_install_has_inactive_jobs_private_config_and_works_offline(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            installer.install(home)
            config = home / '.config/swvpn/.env'
            self.assertEqual(config.stat().st_mode & 0o777, 0o600)
            for path in (home / 'Library/LaunchAgents').glob('*.plist'):
                job = plistlib.loads(path.read_bytes())
                self.assertIs(job['RunAtLoad'], False)
                self.assertNotIn('KeepAlive', job)
                self.assertEqual(job['EnvironmentVariables']['HOME'], str(home.resolve()))
            env = dict(os.environ, HOME=str(home.resolve()))
            result = subprocess.run(['/bin/bash', str(home / '.local/bin/swvpn'), 'help'], env=env, capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stderr)
            result = subprocess.run(['/bin/bash', str(home / '.local/bin/swvpn'), 'config', '87'], env=env, capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((home / '.config/swvpn/selection').read_text(), '87\n')
            self.assertEqual(config.read_bytes(), (ROOT / '.env.example').read_bytes())
            result = subprocess.run(['/bin/bash', str(home / '.local/bin/swvpn'), 'on'], env=env, capture_output=True, text=True, timeout=5)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('Replace the example', result.stderr)
            self.assertFalse((home / 'Library/Application Support/SWVPN/desired').exists())

    def test_existing_install_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            target = home / '.local/bin/swvpn'
            target.parent.mkdir(parents=True)
            target.write_text('keep me')
            with self.assertRaises(ValueError): installer.install(home)
            self.assertEqual(target.read_text(), 'keep me')
            self.assertFalse((home / '.swvpn').exists())

    def test_existing_config_is_preserved_and_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            installer.install(home, dry_run=True)
            self.assertEqual(list(home.iterdir()), [])
            config = home / '.config/swvpn/.env'
            config.parent.mkdir(parents=True)
            config.write_text('NETWORK_SERVICE=Ethernet\n')
            installer.install(home)
            self.assertEqual(config.read_text(), 'NETWORK_SERVICE=Ethernet\n')
