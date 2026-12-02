"""Armchair Tracer's names, install, uninstall, README and Codex environment, offline and public: it reads no private
data. Fake Codex and fake Claude Code programs only (under TMPDIR), scratch HOMEs, scratch copies of the package; never
the real programs. Each assertion message starts with the part it checks."""
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import bridge  # noqa: E402
import captions  # noqa: E402
import codex_check  # noqa: E402
import install  # noqa: E402
import live_check  # noqa: E402

NAME = 'Armchair Tracer'
HOST_NAME = 'com.armchair_tracer.bridge'
OLD_HOST = 'com.podcast_evidence.mark_card'
NODE = os.environ.get('NODE', 'node')                      # the extension tests' Node, as in the older tests
CHROME_NAME = re.compile(r'[a-z0-9_]+(\.[a-z0-9_]+)*')      # Chrome's rule for a native-messaging host name
ALLOWED = {'HOME', 'USER', 'LOGNAME', 'LANG', 'TMPDIR', 'SHELL', 'PATH'}
SECRETS = {'OPENAI_API_KEY': 'k', 'CODEX_API_KEY': 'c', 'ANTHROPIC_API_KEY': 'a', 'AWS_SECRET_ACCESS_KEY': 's',
           'GITHUB_TOKEN': 'g', 'HTTPS_PROXY': 'http://proxy.invalid:1'}
CATALOGUE = {'models': [{'slug': 'gpt-6.2-sol', 'visibility': 'list', 'priority': 1, 'default_reasoning_level': 'low',
                         'supported_reasoning_levels': [{'effort': 'low'}, {'effort': 'medium'}]}]}
CODEX = ('#!/bin/sh\nif [ "$1" = --version ]; then echo "codex-cli 0.171.0"; exit 0; fi\n'
         "if [ \"$1 $2\" = \"debug models\" ]; then echo '" + json.dumps(CATALOGUE) + "'; exit 0; fi\nexit 3\n")
OFF_NOTHING = 'nothing to do while this version does not offer it'
SECTIONS = ['What it is', 'Use cases', 'Positioning Notes', "Why it doesn't check whole videos", 'Demo', 'Install',
            'How it works', 'What leaves your Mac', 'FAQ', 'Credits', 'Not affiliated', 'License']
SVG_SHA256 = '85708723640fef1bbdb4e837c3fce790adfef61fc4d83a1bef25518c873450e9'   # assets/architecture.svg as supplied
MIT_TAIL_SHA256 = '21a76c19ae398e37fc00bca26e6850feee362e8188f8507ad44a53475ee62c33'  # the MIT text after the copyright line


def text(rel):
    """A file of this tree as text; '' when it is missing (so that on an older tree a test fails, not errors)."""
    p = ROOT/rel
    return p.read_text(encoding='utf-8') if p.is_file() else ''


def raw(rel):
    """A file of this tree as bytes; b'{}' when it is missing."""
    p = ROOT/rel
    return p.read_bytes() if p.is_file() else b'{}'


def guarded():
    """The offline guard's variables of the caller (clean-guard), kept for every child this file starts."""
    return dict({k: os.environ[k] for k in ('PYTHONPATH', 'PMC_LOOKUP_LOG', 'TMPDIR') if k in os.environ},
                PYTHONDONTWRITEBYTECODE='1')


def tree(home):
    """Every path under a HOME (bytes for files) but Apple's own python3 caches."""
    return {str(p.relative_to(home)): (p.read_bytes() if p.is_file() and not p.is_symlink() else None,
                                       stat.S_IMODE(os.lstat(p).st_mode))
            for p in sorted(Path(home).rglob('*')) if 'Library/Caches' not in str(p.relative_to(home))}


def copy_package(dest):
    """The package as a user gets it: host (without tests), extension, skill and the two command files."""
    shutil.copytree(ROOT/'host', dest/'host', ignore=shutil.ignore_patterns('__pycache__', 'test_*'))
    shutil.copytree(ROOT/'extension', dest/'extension')
    shutil.copytree(ROOT/'skill', dest/'skill', ignore=shutil.ignore_patterns('__pycache__'))
    for f in ('install.command', 'uninstall.command'):
        shutil.copy2(ROOT/f, dest/f)
    return dest


def program(folder, name, text):
    folder.mkdir(parents=True, exist_ok=True)
    p = folder/name
    p.write_text(text)
    p.chmod(0o755)
    return p


def claude(folder, version='2.1.310 (Claude Code)', first='#!/bin/sh'):
    """A fake Claude Code whose --version prints `version` (its lines as given; empty: nothing)."""
    say = ''.join(f"echo '{x}'; " for x in version.split('\n') if x)
    return program(folder, 'claude', f'{first}\nif [ "$1" = --version ]; then {say}exit 0; fi\nexit 3\n')


class Scratch(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = Path(t.name).resolve()
        self.home = self.tmp/'home with space'
        (self.home/'Library/Caches').mkdir(parents=True)
        self.tools = self.tmp/'tools'
        self.codex = program(self.tools, 'codex', CODEX)
        self.nmh = self.home/'Library/Application Support/Google/Chrome/NativeMessagingHosts'
        self.nm = self.nmh/f'{HOST_NAME}.json'
        self.rec = self.home/'Library/Application Support/armchair-tracer'
        self.root = copy_package(self.tmp/'Armchair Tracer folder')

    def run_install(self, *args, root=None, path=None):
        env = dict(guarded(), PATH=path if path is not None else f'{self.tools}:/usr/bin:/bin', HOME=str(self.home),
                   PMC_CODEX_APPS='')
        return subprocess.run([sys.executable, str((root or self.root)/'host/install.py'), *args], capture_output=True,
                              text=True, env=env, timeout=120)

    def run_command_file(self, name, root=None, path=None):
        env = dict(guarded(), PATH=path if path is not None else f'{self.tools}:/usr/bin:/bin', HOME=str(self.home),
                   PMC_CODEX_APPS='')
        return subprocess.run(['/bin/zsh', str((root or self.root)/name)], capture_output=True, text=True, env=env,
                              timeout=120, stdin=subprocess.DEVNULL)


# ---------------------------------------------------------------- the name, the host, the folder, the version
class Names(unittest.TestCase):
    def test_every_user_facing_name_is_armchair_tracer(self):
        m = json.loads(raw('extension/manifest.json'))
        lib = text('extension/lib.js')
        content = text('extension/content.js')
        skill = text('skill/armchair-tracer/SKILL.md')
        texts = {f: text(f) for f in ('README.md', 'install.command', 'uninstall.command')}
        got = {'manifest': m['name'], 'youtube in name': 'youtube' in m['name'].lower(),
               'panel': "node('div', 'Armchair Tracer'" in content, 'copy': "const out = ['Armchair Tracer'];" in lib,
               'old in panel or files': [f for f, t in dict(texts, lib=lib, content=content).items() if 'Podcast mark card' in t],
               'skill': skill.startswith('---\nname: armchair-tracer\n'), 'job': 'You are running the armchair-tracer skill.' in
               __import__('build_job').JOB_MD, 'install': (getattr(install, 'PRODUCT', None), 'shows the same ID for {PRODUCT})' in
               text('host/install.py'))}
        self.assertEqual(got, {'manifest': NAME, 'youtube in name': False, 'panel': True, 'copy': True,
                               'old in panel or files': [], 'skill': True, 'job': True, 'install': (NAME, True)},
                         'the name: every user-facing name is Armchair Tracer (extension, panel, Copy, skill, job, '
                         'install), never with "YouTube" in it')

    def test_a_new_record_names_the_product_and_an_old_one_keeps_its_name(self):
        new = bridge.made_with('codex', {'observed_version': '0.171.0', 'model': 'gpt-6.2-sol'}, 'aaaaaaaaaaa', 61.0,
                               role='codex')
        old = {k: v for k, v in new.items() if k != 'name'}
        lines = [bridge.made_line(new), bridge.made_line(dict(old, product='0.7e.1')), bridge.made_line(None)]
        self.assertEqual((new.get('name'), [x.split(', ')[0] for x in lines]),
                         (NAME, ['Made with Armchair Tracer 0.8', 'Made with podcast-mark-card 0.7e.1',
                                 'Made with: not recorded (cards made before version 0.7c do not record it).']),
                         'the name: made_with names the product; a card made before 0.8 keeps the name it was made '
                         'with, and the not-recorded line names no product')


class PanelName(unittest.TestCase):
    def test_the_panel_names_the_product_a_record_names(self):
        script = ('const L = require(process.argv[1]); const r = m => ({card: {made_with: m}}); console.log(JSON.stringify(['
                  'L.recordedLine(r({name: "Armchair Tracer", product: "0.8"})), L.recordedLine(r({product: "0.7e.1"})), '
                  'L.recordedLine(r(null)), L.renderCard ? L.VERSION : null]))')
        p = subprocess.run([NODE, '-e', script, str(ROOT/'extension/lib.js')], capture_output=True, text=True, timeout=60)
        self.assertEqual((p.returncode, json.loads(p.stdout or 'null')),
                         (0, ['Shown as recorded by Armchair Tracer 0.8.', 'Shown as recorded by podcast-mark-card 0.7e.1.',
                              'Shown as recorded; the version that made it was not recorded (cards made before 0.7c).',
                              '0.8']),
                         'the panel: a reopened card names the product its record names; one made before 0.8 keeps '
                         'podcast-mark-card')


class HostAndFolders(Scratch):
    def test_install_writes_the_new_host_and_folder_and_nothing_of_the_old(self):
        p = self.run_install('install')
        doc = json.loads(self.nm.read_bytes()) if self.nm.is_file() else {}
        bg = text('extension/background.js')
        names = [k for k in tree(self.home) if 'podcast' in k.lower()]
        self.assertEqual((p.returncode, doc.get('name'), bool(CHROME_NAME.fullmatch(install.NAME)),
                          f"const HOST = '{HOST_NAME}';" in bg, (self.rec/'install.json').is_file(),
                          (self.rec/'footprint.json').is_file(), names, doc.get('description')),
                         (0, HOST_NAME, True, True, True, True, [], 'Armchair Tracer bridge'),
                         'the host and folders: the native host is com.armchair_tracer.bridge (a valid Chrome host name, the '
                         'service worker names it too) and the record folder is armchair-tracer; nothing is written '
                         'under the old names')

    def test_the_staging_folder_and_the_skill_folder_have_the_new_name(self):
        self.assertEqual((live_check.STAGE_DIR, getattr(live_check, 'STAGE_MARK_TEXT', None), (ROOT/'skill/armchair-tracer').is_dir(),
                          (ROOT/'skill/podcast-mark-card').exists()),
                         ('armchair-tracer', b'armchair-tracer PDF staging folder\n', True, False),
                         'the host and folders: the PDF staging folder and the skill folder carry the new name')


class Version(unittest.TestCase):
    def test_one_version_everywhere(self):
        m = json.loads(raw('extension/manifest.json'))
        found = [re.findall(r"const (?:WORKER|VERSION) = '([^']+)'", text(f'extension/{f}'))
                 for f in ('background.js', 'lib.js')]
        self.assertEqual((m['version'], m['version_name'], found, bridge.product_version()),
                         ('0.13.0', '0.8', [['0.8'], ['0.8']], '0.8'),
                         'the version: 0.13.0, version_name 0.8 in the manifest, the service worker and the panel')


# ---------------------------------------------------------------- an install made before the rename
class OldInstall(Scratch):
    def plant(self, gone=False):
        old = self.tmp/'old folder'
        if not gone:
            program(old/'host', 'install.py', '# the old install.py: never run by this test\n')
        self.nmh.mkdir(parents=True, exist_ok=True)
        m = self.nmh/f'{OLD_HOST}.json'
        m.write_text(json.dumps({'name': OLD_HOST, 'path': str(old/'host/native_host.py'), 'type': 'stdio'}))
        rec = self.home/'Library/Application Support/podcast-mark-card'
        rec.mkdir(parents=True, exist_ok=True)
        (rec/'install.json').write_text('{"v": 1}\n')
        return old, m, rec

    def old_state(self, m, rec):
        return {p: p.read_bytes() if p.is_file() else None for p in [m, *(sorted(rec.iterdir()) if rec.is_dir() else [])]}

    def test_an_old_install_is_named_with_its_command_and_never_touched(self):
        old, m, rec = self.plant()
        before = self.old_state(m, rec)
        i = self.run_install('install')
        c = self.run_install('check')
        u = self.run_install('uninstall')
        warn = [x for x in c.stdout.split('\n') if 'older version' in x]
        want = (f'WARN  older version: Podcast mark card (this product before 0.8) is still installed: {m} starts '
                f'{old}/host/native_host.py. This install never removes another program\'s files. To remove it, run: '
                f'python3 "{old}/host/install.py" uninstall')
        self.assertEqual((i.returncode, c.returncode, warn, u.returncode, self.old_state(m, rec) == before,
                          'older version' in i.stdout),
                         (0, 0, [want], 0, True, True),
                         'an older install: an install from before the rename is named in a WARN line with the one command '
                         'that removes it, and install, the doctor and uninstall never change it')

    def test_an_old_bridge_whose_folder_is_gone_or_only_its_folder_left(self):
        _, m, rec = self.plant(gone=True)
        a = [x for x in self.run_install('check').stdout.split('\n') if 'older version' in x]
        m.unlink()
        b = [x for x in self.run_install('check').stdout.split('\n') if 'older version' in x]
        shutil.rmtree(rec)
        c = [x for x in self.run_install('check').stdout.split('\n') if 'older version' in x]
        self.assertEqual((a, b, c),
                         ([f'WARN  older version: Podcast mark card (this product before 0.8) left its bridge file {m}, '
                           'whose folder is gone, so it does nothing; this install never removes it. You may delete '
                           'that file yourself.'],
                          [f'WARN  older version: Podcast mark card (this product before 0.8) left its folder {rec}; this '
                           'install does not use or remove it. You may delete it yourself once you no longer need it.'],
                          []),
                         'an older install: a left bridge file or folder is named and left; with neither there is no line')


# ---------------------------------------------------------------- the licence
COPYRIGHT = re.compile(r'Copyright (\(c\)|\u00a9) 2026 ([^()<>@]+) \(([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\)')


def copyright_line(rel):
    """(line number, name, address) of the copyright line: LICENSE line 3, or README.md's first line after
    "## License" that is not blank; None when that line is not `Copyright (c) 2026 NAME (ADDRESS)` (© in the README)."""
    lines = text(rel).split('\n')
    if rel == 'LICENSE':
        k = 3
    else:
        after = lines.index('## License') + 1 if '## License' in lines else len(lines)
        k = next((n for n, x in enumerate(lines[after:], after + 1) if x.strip()), 0)
    m = COPYRIGHT.fullmatch(lines[k - 1]) if 0 < k <= len(lines) else None
    want = '(c)' if rel == 'LICENSE' else '\u00a9'
    return (k, m.group(2), m.group(3)) if m and m.group(1) == want and m.group(2) == m.group(2).strip() else None


class LicenseFile(unittest.TestCase):
    def test_mit_with_one_copyright_line_naming_a_person_and_an_address(self):
        lines = text('LICENSE').split('\n') + ['', '', '']
        tail = '\n'.join(lines[3:-3])
        self.assertEqual((lines[0], copyright_line('LICENSE') is not None, hashlib.sha256(tail.encode()).hexdigest()),
                         ('MIT License', True, MIT_TAIL_SHA256),
                         'the licence: LICENSE is the MIT licence; line 3 is \"Copyright (c) 2026 NAME (ADDRESS)\" and '
                         'the MIT text after it is unchanged')

    def test_the_readme_names_the_same_person_and_address_once(self):
        lic, readme = copyright_line('LICENSE'), copyright_line('README.md')
        r = text('README.md').split('\n')
        who = re.compile('|'.join(r'\b' + re.escape(w) + r'\b' for w in lic[1].split()) if lic else r'\0')
        self.assertEqual((lic is not None and readme is not None and readme[1:] == lic[1:],
                          [n for n, x in enumerate(r, 1) if who.search(x) and not (readme and n == readme[0])],
                          [f for f in ('docs/details.md', 'docs/sources.md') if who.search(text(f))]),
                         (True, [], []),
                         'the licence: the README\'s copyright line under \"## License\" names the person and the '
                         'address of LICENSE line 3, and no other line of the README or the docs names that person, '
                         'by either name')


# ---------------------------------------------------------------- C: the README and the docs
class Readme(unittest.TestCase):
    def setUp(self):
        self.r = text('README.md')

    def test_the_sections_in_their_order(self):
        self.assertEqual((self.r.split('\n')[0], re.findall(r'^## (.+)$', self.r, re.M)), ('# Armchair Tracer', SECTIONS),
                         'the README: its sections, in their order')

    def test_the_facts_the_code_can_check(self):
        js = text('extension/captions.js')
        schema = json.loads(raw('skill/armchair-tracer/assets/card.schema.json'))
        skill = text('skill/armchair-tracer/SKILL.md')
        cfg = json.loads(raw('host/harnesses.json'))
        offered = sorted(k for k, v in cfg.items() if not k.startswith('_') and isinstance(v, dict) and v.get('offered') is True)
        cmd = [x for x in text('install.command').split('\n') if x.startswith('/usr/bin/python3 ')]
        got = {'6,000 words': ('(at most 6,000 words)' in self.r, captions.MAX_WORDS, 'const MAX_WORDS = 6000;' in js),
               'three claims': ('at most three claims near the mark' in self.r,
                                schema.get('properties', {}).get('testable_claims', {}).get('maxItems'), 'Use 0 to 3 testable claims' in skill),
               'Codex only': ('are currently not offered in this version' in self.r, offered),
               'install': ('`python3 host/install.py install`' in self.r, 'install.py install' in install.USAGE,
                           cmd == ['/usr/bin/python3 host/install.py install --finder'], '`install.command`' in self.r),
               'name': (self.r.split('\n')[0][2:], json.loads(raw('extension/manifest.json'))['name']),
               'links': [x for x in re.findall(r'\]\(([^)#]+)\)', self.r) if not x.startswith('http') and not (ROOT/x).exists()]}
        self.assertEqual(got, {'6,000 words': (True, 6000, True), 'three claims': (True, 3, True),
                               'Codex only': (True, ['codex']), 'install': (True, True, True, True),
                               'name': (NAME, NAME), 'links': []},
                         'the README: every fact of the README the code can check holds: the 6,000-word limit, the '
                         'three-claim cap, only Codex offered, the install command, the name; its links exist')

    def test_the_docs_hold_no_private_reference(self):
        docs = {f: text(f) for f in ('README.md', 'docs/details.md', 'docs/sources.md')}
        bad = re.compile(r'\bE[0-9]{1,3}\b|\b[A-Z]{1,2}:[0-9]+|\brepo:|\bcheckpoints:|vaults?/|\.hermes|/Users/'
                         r'|(?<![0-9a-f])[0-9a-f]{12}(?![0-9a-f])')
        self.assertEqual({f: bad.findall(t) for f, t in docs.items() if bad.search(t)}, {},
                         'the README: the README and docs hold no vault or home path, line reference, decision id or run ID')

    def test_the_architecture_diagram_is_the_supplied_one(self):
        self.assertEqual(hashlib.sha256(raw('docs/architecture.svg')).hexdigest(), SVG_SHA256,
                         'the README: docs/architecture.svg is the supplied diagram, as it was supplied')


# ---------------------------------------------------------------- Claude Code never fails a Codex install
class ClaudeWhileOff(Scratch):
    def test_an_old_or_odd_claude_code_is_a_warn_and_install_ends_done(self):
        out = {}
        for label, version in (('older', '2.1.309 (Claude Code)'), ('two lines', '2.1.310 (Claude Code)\nupdate available'),
                               ('none', '')):
            claude(self.tools, version)
            p = self.run_install('install')
            out[label] = (p.returncode, [x[:6] for x in p.stdout.split('\n') if x.startswith(('FAIL', 'WARN  claude claude'))],
                          any(x.startswith('WARN  claude claude') and x.endswith('nothing to do while this version does '
                              'not offer it') and 'update Claude Code' not in x for x in p.stdout.split('\n')))
        self.assertEqual(out, {k: (0, ['WARN  '], True) for k in out},
                         'Claude Code while off: with Codex set up, an older Claude Code, a two-line --version answer or none is a '
                         'WARN with nothing to do, and install ends Done (exit 0)')

    def test_a_changed_claude_entry_is_a_warn_while_not_offered(self):
        claude(self.tools)
        f = self.root/'host/harnesses.json'
        raw = json.loads(f.read_bytes())
        raw['claude']['cmd'] = raw['claude']['cmd'] + ['--verbose']
        f.write_text(json.dumps(raw, indent=1))
        p = self.run_install('install')
        lines = [x for x in p.stdout.split('\n') if x.startswith(('FAIL', 'WARN  claude claude'))]
        self.assertEqual((p.returncode, [x[:20] for x in lines], [x.endswith(OFF_NOTHING) for x in lines]),
                         (0, ['WARN  claude claude:'], [True]),
                         'Claude Code while off: a Claude Code entry that differs from the tested command is a WARN with nothing to '
                         'do while this version does not offer it, never a FAIL')

    def test_a_claude_code_whose_node_is_missing_does_not_refuse_install(self):
        cl = claude(self.tools, first='#!/usr/bin/env node')
        p = self.run_install('install')
        rec = json.loads((self.rec/'install.json').read_bytes()) if (self.rec/'install.json').is_file() else {}
        harness = [x for x in p.stdout.split('\n') if x.startswith(('FAIL  harness claude', 'WARN  harness claude'))]
        self.assertEqual((p.returncode, rec.get('claude'), rec.get('claude_node'), [x[:20] for x in harness],
                          'needs node' in ''.join(harness), [x.endswith(OFF_NOTHING) for x in harness]),
                         (0, str(cl), None, ['WARN  harness claude'], True, [True]),
                         'Claude Code while off: a Claude Code that needs a Node which is not on the PATH no longer refuses install; '
                         'it is recorded and the doctor says why in a WARN line')


# ---------------------------------------------------------------- Codex gets the allow-list environment
class CodexEnvironment(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = Path(t.name).resolve()

    def test_a_codex_card_gets_only_the_allow_list(self):
        fake = program(self.tmp, 'codex', '#!/bin/sh\n/usr/bin/env > "$3/_harness/env.txt"\n')   # $3: the job folder
        d = self.tmp/'run'
        (d/'job'/'_harness').mkdir(parents=True)
        (d/'job'/'JOB.md').write_text('a job\n')
        H = {'cmd': [str(fake), 'exec', '-C', '{job}', '{prompt}'], 'path': [], '_role': 'codex'}
        with patch.dict(os.environ, dict(SECRETS, LC_CTYPE='UTF-8')):
            rc = bridge._run_harness(H, d/'job', 30)
        shell = {'PWD', 'SHLVL', '_', 'OLDPWD', '__CF_USER_TEXT_ENCODING'}    # what /bin/sh or macOS add themselves
        seen = sorted({x.split('=', 1)[0] for x in (d/'job/_harness/env.txt').read_text().split('\n') if '=' in x} - shell)
        launch = json.loads((d/'launch.json').read_bytes())
        self.assertEqual((rc, [k for k in seen if k in SECRETS], [k for k in seen if k not in ALLOWED and not k.startswith('LC_')],
                          launch.get('env_names') == seen),
                         (0, [], [], True),
                         'the Codex environment: a Codex card gets only HOME, USER, LOGNAME, LANG, TMPDIR, SHELL, LC_* and PATH: no '
                         'API key reaches it; launch.json names the variables it was given')

    def test_the_codex_probes_get_it_too(self):
        log = self.tmp/'probe-env.json'
        fake = program(self.tmp, 'codex', '#!/usr/bin/python3\nimport json, os, sys\n'
                       f'open({str(log)!r}, "a").write(json.dumps(sorted(os.environ)) + "\\n")\n'
                       'if sys.argv[1:] == ["--version"]: print("codex-cli 0.171.0")\n'
                       f'elif sys.argv[1:] == ["debug", "models"]: print({json.dumps(json.dumps(CATALOGUE))})\n')
        cfg = {'_codex': {'bin': str(fake), 'version': '0.171.0', 'model': 'gpt-6.2-sol', 'probe_timeout_s': 30},
               'codex': {'cmd': [str(fake), 'exec', '-m', 'gpt-6.2-sol'], 'path': [], '_role': 'codex'}}
        with patch.dict(os.environ, SECRETS):
            r = codex_check.check(cfg['codex'], cfg)
        seen = [json.loads(x) for x in log.read_text().split('\n') if x]
        self.assertEqual((r['ok'], len(seen), sorted({k for s in seen for k in s if k in SECRETS})), (True, 2, []),
                         'the Codex environment: codex --version and codex debug models get the same allow list')


# ---------------------------------------------------------------- no Codex, uninstall elsewhere, the panel, the command files
class DeveloperCheck(Scratch):
    def test_without_prepared_transcripts_the_usage_offers_check_only_and_check_dev_is_refused(self):
        usage = ('usage: install.py install [--codex /path/to/codex] [--claude /path/to/claude] [--finder] | install.py '
                 'uninstall | install.py remove-cards | install.py check\n')
        p, q = self.run_install('check', '--dev'), self.run_install('remove')
        self.assertEqual(((self.root/'data').exists(), p.returncode, p.stdout, p.stderr, q.returncode, q.stderr,
                          (self.home/'Library/Application Support').exists()),
                         (False, 2, '', usage, 2, usage, False),
                         'the developer check: a copy without prepared transcripts offers `check` only in its usage '
                         'line and refuses `check --dev` with that line, writing nothing')


class NoCodex(Scratch):
    def test_with_no_codex_the_refusal_names_codex_only(self):
        p = self.run_install('install', path='/usr/bin:/bin')
        self.assertEqual((p.returncode, p.stderr, self.rec.exists()),
                         (2, "install rule: no Codex was found on this Terminal's PATH, and this version makes cards with "
                             'Codex only. Install Codex and log it in with ChatGPT, then run python3 host/install.py '
                             'install again, or give its path with --codex /path/to/codex\n', False),
                         'no Codex: with neither program, install names Codex only and writes nothing')


class UninstallElsewhere(Scratch):
    def two(self):
        other = copy_package(self.tmp/'other folder')
        a = self.run_install('install')
        b = self.run_install('install', root=other)
        bridge_settings = self.rec/'settings.json'
        self.rec.mkdir(parents=True, exist_ok=True)
        bridge_settings.write_text('{"v": 1, "quota_warning": false}\n')
        os.chmod(bridge_settings, 0o600)
        return other, a, b

    def test_uninstall_where_the_bridge_runs_from_another_folder_removes_nothing_and_says_how(self):
        before = tree(self.home)
        other, a, b = self.two()
        u = self.run_install('uninstall')
        lines = u.stdout.split('\n')
        kept = {f: (self.rec/f).exists() for f in ('install.json', 'footprint.json', 'settings.json')}
        nxt = [x for x in lines if x.startswith(('Nothing was removed', 'Next:', 'The manifest install replaced'))]
        u2 = self.run_install('uninstall', root=other)
        (self.home/'Library/Caches').mkdir(parents=True, exist_ok=True)
        self.assertEqual((a.returncode, b.returncode, u.returncode, kept,
                          f'left: {self.rec}/settings.json: the bridge now runs from another folder ({other}), whose '
                          'install uses it' in lines, nxt, u2.returncode, tree(self.home) == before),
                         (0, 0, 1, {'install.json': True, 'footprint.json': True, 'settings.json': True}, True,
                          [f'Nothing was removed: the bridge runs from {other}. To remove it, run uninstall from that '
                           f'folder: python3 "{other}/host/install.py" uninstall'], 0, True),
                         'uninstall elsewhere: uninstall from a folder whose bridge now runs from another removes nothing '
                         '(settings.json included), says how to remove that bridge, says neither "Next: Remove" nor '
                         '"not restored", exits 1; that folder\'s uninstall then leaves the HOME as before')

    def test_a_gone_folder_and_a_relative_path(self):
        self.run_install('install')
        doc = json.loads(self.nm.read_bytes()) if self.nm.is_file() else {}
        self.nm.parent.mkdir(parents=True, exist_ok=True)
        out = {}
        for label, path in (('gone', '/gone/host/native_host.py'), ('relative', 'x/native_host.py')):
            self.nm.write_text(json.dumps(dict(doc, path=path)))
            u = self.run_install('uninstall')
            out[label] = (u.returncode, [x for x in u.stdout.split('\n') if x.startswith(('Nothing', 'left: ' + str(self.rec/'install.json')))])
        self.assertEqual(out, {'gone': (1, [f'left: {self.rec}/install.json: the bridge now runs from another folder '
                                            '(/gone), whose install uses it',
                                            "Nothing was removed: the bridge's manifest names /gone/host/native_host.py, "
                                            'which is not an installed folder. To remove the bridge, run python3 '
                                            'host/install.py install in this folder, then python3 host/install.py uninstall']),
                               'relative': (1, [f'left: {self.rec}/install.json: the bridge now runs from another folder '
                                                '(x/native_host.py), whose install uses it',
                                                "Nothing was removed: the bridge's manifest names x/native_host.py, which "
                                                'is not an installed folder. To remove the bridge, run python3 '
                                                'host/install.py install in this folder, then python3 host/install.py '
                                                'uninstall'])},
                         'uninstall elsewhere: a manifest naming a folder that is gone, or a relative path, says how to finish from '
                         'here and names the path as written')

    def test_a_replaced_manifest_is_not_said_when_this_uninstall_removed_nothing(self):
        other = copy_package(self.tmp/'other folder')
        self.run_install('install', root=other)
        self.run_install('install')                       # this folder replaces the other's manifest ...
        self.run_install('install', root=other)           # ... and the other replaces this one's again
        u = self.run_install('uninstall')
        self.assertEqual((u.returncode, [x for x in u.stdout.split('\n') if 'not restored' in x or x.startswith('Next:')]),
                         (1, []),
                         'uninstall elsewhere: an uninstall that removed nothing says neither "not restored" nor "Next: Remove"')

    def test_the_uninstall_command_file_ends_not_done_then(self):
        self.two()
        w = self.run_command_file('uninstall.command')
        self.assertEqual((w.returncode, w.stdout.rstrip('\n').split('\n')[-1]),
                         (1, 'Not done (exit 1): read the lines above; each names the next step. You can close this '
                             'window.'),
                         'uninstall elsewhere: uninstall.command ends "Not done" when nothing was removed')

    def test_without_the_manifest_the_record_is_removed(self):
        self.run_install('install')
        self.nm.unlink(missing_ok=True)
        u = self.run_install('uninstall')
        self.assertEqual((u.returncode, u.stdout.split('\n')[0], (self.rec/'install.json').exists()),
                         (0, f'nothing to remove: {self.nm}', False),
                         'uninstall elsewhere: with the manifest gone the bridge does not run elsewhere: the '
                         'record is removed')


class OffHarnessName(unittest.TestCase):
    def test_the_panel_names_an_off_harness_by_its_product_name(self):
        lib = text('extension/lib.js')
        self.assertEqual("(PRODUCTS.get(o && o.name) || text(o && o.name)) + ' is off: '" in lib, True,
                         'the panel: a harness that is off is named by its product name (Codex, Claude Code)')


class CommandFiles(Scratch):
    def test_install_command_ends_not_done_on_a_failing_doctor_and_done_on_a_passing_one(self):
        self.codex.unlink()
        claude(self.tools)
        bad = self.run_command_file('install.command')
        shutil.rmtree(self.rec, ignore_errors=True)
        self.nm.unlink(missing_ok=True)
        program(self.tools, 'codex', CODEX)
        good = self.run_command_file('install.command')
        self.assertEqual((bad.returncode, bad.stdout.rstrip('\n').split('\n')[-1], good.returncode,
                          good.stdout.rstrip('\n').split('\n')[-1]),
                         (1, 'Not done (exit 1): read the lines above; each names the next step. You can close this '
                             'window.', 0, 'Done: the bridge is installed and the doctor passed. Reload any open YouTube '
                                           'tab. You can close this window.'),
                         'the command files: install.command ends "Not done" when the doctor fails (Claude '
                         'Code alone) and "Done" when it passes')


if __name__ == '__main__':
    unittest.main()
