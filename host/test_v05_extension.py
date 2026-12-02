"""The extension, offline: manifest scope, banned code, and the Node DOM-stub tests."""
import json
import os
import re
import subprocess
import unittest

import build_job as bj

ROOT = bj.ROOT
EXT = ROOT/'extension'
NODE = os.environ.get('NODE', 'node')
BANNED = [r'innerHTML', r'outerHTML', r'insertAdjacentHTML', r'\beval\s*\(', r'\bnew\s+Function\b', r'document\.write',
          r'\bfetch\s*\(', r'XMLHttpRequest', r'WebSocket', r'EventSource', r'sendBeacon', r'\bimport\s*\(',
          r'importScripts', r'\bkey(down|up|press)\b', r'chrome\.(tabs|scripting|storage|commands)\b']


class Extension(unittest.TestCase):
    def test_manifest_scope(self):
        m = json.loads((EXT/'manifest.json').read_bytes())
        self.assertEqual(sorted(m), ['background', 'content_scripts', 'description', 'key', 'manifest_version', 'name',
                                     'permissions', 'version', 'version_name'])   # with the version's name and the key
        self.assertEqual((m['manifest_version'], m['version'], m['version_name']), (3, '0.13.0', '0.8'))
        self.assertEqual(m['permissions'], ['nativeMessaging'])
        self.assertEqual(m['background'], {'service_worker': 'background.js'})
        self.assertEqual(m['content_scripts'], [{'matches': ['https://www.youtube.com/*'], 'js': ['lib.js', 'captions.js', 'content.js'],
                                                 'run_at': 'document_idle'}])
        self.assertEqual(sorted(p.name for p in EXT.iterdir() if not p.name.startswith('.')),   # not Finder's .DS_Store
                         ['background.js', 'captions.js', 'content.js', 'lib.js', 'manifest.json'])

    def test_no_html_parsing_eval_network_or_shortcuts(self):
        for f in sorted(EXT.glob('*.js')):
            text = f.read_text()
            for pattern in BANNED:
                with self.subTest(file=f.name, pattern=pattern):
                    self.assertIsNone(re.search(pattern, text))
        self.assertIn("watched() !== S.video", (EXT/'content.js').read_text())   # replies for another video are dropped

    def test_dom_stub_with_pinned_node(self):
        p = subprocess.run([NODE, ROOT/'host/test_v05_extension.cjs', EXT], capture_output=True, text=True)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, 'extension tests: 4 passed\n', ''))


if __name__ == '__main__':
    unittest.main()
