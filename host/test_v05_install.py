"""The install script, run against a temporary HOME with a space in its path. Install takes
no extension ID (the ID is the key's) and records this user's Codex in install.json; uninstall removes exactly what
install wrote. The fake Codex lives in a temporary folder; nothing real is started."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import build_job as bj

ROOT = bj.ROOT
SCRIPT = ROOT/'host/install.py'
HOST = (ROOT/'host/native_host.py').resolve()
ID = 'imogkchpcnijmneihalmmhncgiodifcb'            # from extension/manifest.json's key
REL = 'Library/Application Support/Google/Chrome/NativeMessagingHosts'
USER = 'Library/Application Support/armchair-tracer'
FAKE = '#!/bin/sh\nif [ "$1" = --version ]; then echo "codex-cli 0.171.0"; exit 0; fi\n' \
       'if [ "$1 $2" = "debug models" ]; then echo \'{"models": [{"slug": "gpt-6.2-sol", "visibility": "list", "priority": 1, "default_reasoning_level": "low", "supported_reasoning_levels": [{"effort": "low"}, {"effort": "medium"}]}]}\'; exit 0; fi\nexit 3\n'


class Install(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)/'home with space'
        self.dir = self.home/REL
        self.manifest = self.dir/'com.armchair_tracer.bridge.json'
        self.record = self.home/USER/'install.json'
        self.tools = Path(tmp.name)/'tools'; self.tools.mkdir()
        self.codex = self.tools/'codex'; self.codex.write_text(FAKE); self.codex.chmod(0o755)

    def run_script(self, *args, path=None):
        env = {'PATH': path if path is not None else f'{self.tools}:/usr/bin:/bin', 'HOME': str(self.home)}
        return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, env=env, timeout=120)

    def expect(self, p, code, out='', err=''):
        self.assertEqual((p.returncode, p.stdout, p.stderr), (code, out, err))

    def head(self, p, *lines):
        self.assertEqual((p.returncode, p.stdout.split('\n')[:len(lines)], p.stderr), (0, list(lines), ''), p.stdout)

    def test_install_idempotent_uninstall_only_that_file(self):
        self.assertTrue(HOST.is_absolute() and os.access(HOST, os.X_OK))
        self.dir.mkdir(parents=True)
        sibling = self.dir/'com.example.other.json'; sibling.write_bytes(b'{"other": true}\n')
        said = [f'codex: {self.codex}', f'extension ID: {ID} (chrome://extensions shows the same ID for Armchair Tracer)']
        self.head(self.run_script('install'), f'installed: {self.manifest}', f'installed: {self.record}', *said)
        doc = json.loads(self.manifest.read_bytes())
        self.assertEqual(doc, {'name': 'com.armchair_tracer.bridge',
                               'description': 'Armchair Tracer bridge', 'path': str(HOST),
                               'type': 'stdio', 'allowed_origins': [f'chrome-extension://{ID}/']})
        self.assertEqual(json.loads(self.record.read_bytes()), {'v': 1, 'codex': str(self.codex), 'node': None,
                                                                'seen': {'codex': 'codex-cli 0.171.0', 'node': None}})
        self.assertEqual((oct(self.manifest.stat().st_mode & 0o777), oct(self.record.stat().st_mode & 0o777)),
                         ('0o644', '0o600'))
        before = [(f.stat().st_ino, f.stat().st_mtime_ns) for f in (self.manifest, self.record)]
        self.head(self.run_script('install'), f'unchanged: {self.manifest}', f'unchanged: {self.record}', *said)
        self.assertEqual([(f.stat().st_ino, f.stat().st_mtime_ns) for f in (self.manifest, self.record)], before)
        other = self.tools/'cx-tool'; other.write_text(FAKE); other.chmod(0o755)
        self.head(self.run_script('install', '--codex', str(other)), f'unchanged: {self.manifest}', f'updated: {self.record}',
                  f'codex: {other}', said[1])
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), sorted(['com.example.other.json', self.manifest.name]))
        foot = self.record.parent/'footprint.json'                       # uninstall says each thing
        tail = ['Next: in Chrome, open chrome://extensions and press Remove on Armchair Tracer.',
                'Left as they are:', 'The way back: python3 host/install.py install', '']
        for want in ([f'removed: {self.manifest}', f'removed: {self.record}', f'removed: {foot}',
                      f'removed: {self.record.parent}'], [f'nothing to remove: {self.manifest}', f'nothing to remove: {self.record}']):
            p = self.run_script('uninstall')
            lines = p.stdout.split('\n')
            self.assertEqual((p.returncode, lines[:len(want)], lines[len(want)], lines[len(want) + 1][:17],
                              lines[len(want) + 2:], p.stderr), (0, want, *tail[:2], tail[2:], ''), p.stdout)
        self.assertEqual([p.name for p in self.dir.iterdir()], ['com.example.other.json'])
        self.assertEqual(sibling.read_bytes(), b'{"other": true}\n')

    def test_install_refuses_bad_arguments_and_writes_nothing(self):
        usage = ('usage: install.py install [--codex /path/to/codex] [--claude /path/to/claude] [--finder] | install.py '
                 'uninstall | install.py remove-cards | install.py check'
                 + (' [--dev]' if bj.PREPARED_FILE.is_file() else '') + '\n')   # --dev: a copy with prepared transcripts
        for args in ([], ['install', ID], ['install', '--codex'], ['remove'], ['uninstall', ID], ['check', '--all'],
                     ['remove-cards', 'yes'], ['install', '--finder', '--finder']):
            with self.subTest(args=args):
                self.expect(self.run_script(*args), 2, err=usage)
        self.expect(self.run_script('install', path='/usr/bin:/bin'), 2,
                    err="install rule: no Codex was found on this Terminal's PATH, and this version makes cards with Codex "
                        'only. Install Codex and log it in with ChatGPT, then run python3 host/install.py install again, or '
                        'give its path with --codex /path/to/codex\n')   # Codex only
        plain = self.tools/'plain'; plain.write_text(FAKE)
        self.expect(self.run_script('install', '--codex', str(plain)), 2,
                    err=f'codex rule: {plain} is not an executable file; give the Codex program with --codex /path/to/codex\n')
        self.assertFalse((self.home/'Library/Application Support').exists())   # (Apple's python3 may cache in Library/Caches)


if __name__ == '__main__':
    unittest.main()
