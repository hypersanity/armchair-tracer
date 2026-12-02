#!/usr/bin/env python3
"""Install or remove Armchair Tracer's bridge for this user (macOS, Google Chrome), and the doctor.

  python3 host/install.py install [--codex /path/to/codex] [--claude /path/to/claude]
  python3 host/install.py uninstall
  python3 host/install.py remove-cards       # removes the card run folders, after asking
  python3 host/install.py check              # the doctor: PASS, WARN or FAIL per item; exit 1 if any item fails

How the parts meet: Chrome starts the native host (host/native_host.py) for the extension whose ID a manifest allows;
the host starts the user's own Codex for a card. install writes the two files that make this work, each through a
fresh temporary file of its own:
  ~/Library/Application Support/Google/Chrome/NativeMessagingHosts/com.armchair_tracer.bridge.json  (mode 0644)
  ~/Library/Application Support/armchair-tracer/install.json  (mode 0600; host/user_config.py)
plus footprint.json beside install.json (which Chrome-side folders it made, and whether it replaced a manifest that
started another folder's host), then runs the doctor and prints its lines (exit 1 when an item fails). Running install
again with nothing changed changes nothing. No other manifest is read, written or removed.

The extension ID is computed from extension/manifest.json's own "key" (one line of standard base64 of a DER public
key, decoded strictly): the first 32 hex digits of the SHA-256 of those bytes, each written a-p. So the ID is the same
on every Mac and nobody copies it by hand; it names the extension, it does not prove where the folder came from. The
ID is pinned (EXTENSION_ID): a fork that ships its own key changes that one constant.

Codex is the program given with --codex, else the first `codex` on the PATH of the Terminal that runs install,
recorded as found (a link is never resolved, and the host never searches PATH later). A `#!/usr/bin/env node` Codex
(the npm install) is recorded with the first `node` on that PATH, so the host can start it under Chrome's minimal
environment. When no codex is on the PATH but the Codex app or the ChatGPT app has its own (APP_CODEX; the ChatGPT
app's codex-cli folder is read through its codex-package.json, safely, without starting anything), install prints the
exact --codex command and writes nothing; `install --finder` (the double-click file) asks once instead. Claude Code is
found the same way (--claude, the PATH, then ~/.local/bin/claude) and recorded; while host/harnesses.json does not offer
it, nothing about it makes install refuse or a doctor line FAIL. With no Codex found, the refusal names Codex only.

uninstall removes exactly what install recorded, each with its own line: the manifest (only when it starts this
folder's host), install.json, footprint.json, settings.json, the armchair-tracer folder and the Chrome-side folders
install made, when empty. When the manifest starts another folder's host, it removes nothing, names the command that
does, and exits 1. Cards in runs/ are never touched; `remove-cards` removes the card run folders only after the
answer yes typed in Terminal, and never while a card runs.

`check` (the doctor) looks at python3 as Chrome's PATH finds it, where the folder lies (a warning inside Desktop,
Documents or Downloads), the manifest, the host answering a config message under Chrome's minimal environment, each
harness and, for Codex, codex_check (`codex --version` and `codex debug models`; never a model turn). Every FAIL line
ends with a next step. An install made before the rename (host com.podcast_evidence.mark_card, folder
podcast-mark-card) is never read, changed or removed; the doctor names it in a WARN line with the command that removes
it. A copy that holds prepared transcripts in data/ (with data/prepared-clips.json) also offers `check --dev`, which
adds the hash of each prepared export; the doctor otherwise reads nothing in data/ and writes nothing.
"""
import base64
import hashlib
import json
import os
import pathlib
import re
import struct
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True          # the doctor must leave the repository as it found it
NAME = 'com.armchair_tracer.bridge'                 # the native host's name (Chrome: a-z 0-9 _ .)
OLD_NAME = 'com.podcast_evidence.mark_card'         # the name before 0.8; never written or removed here
PRODUCT = 'Armchair Tracer'
OLD_PRODUCT = 'Podcast mark card'                   # what Chrome called the extension before 0.8
HERE = pathlib.Path(__file__).resolve().parent
HOST = HERE / 'native_host.py'
EXTENSION = HERE.parent / 'extension'
sys.path.insert(0, str(HERE))
import user_config  # noqa: E402

SYSTEM_PATH = ('/usr/bin', '/bin', '/usr/sbin', '/sbin')          # what Chrome's minimal environment gives (bridge)
BASE64 = re.compile(r'[A-Za-z0-9+/]+={0,2}')
CODEX_VERSION = re.compile(r'codex-cli [0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z][0-9A-Za-z.-]{0,39})?')
CLAUDE_VERSION = re.compile(r'[0-9]+\.[0-9]+\.[0-9]+[ -~]{0,60}')
NODE_VERSION = re.compile(r'v[0-9]+\.[0-9]+\.[0-9]+')
PROTECTED = ('Desktop', 'Documents', 'Downloads')                 # macOS may refuse a program Chrome starts there
INSTALL = 'run python3 host/install.py install'
AGAIN = INSTALL + ' again'
DEV_DATA = HERE.parent / 'data' / 'prepared-clips.json'           # only in a copy with prepared transcripts
USAGE = ('usage: install.py install [--codex /path/to/codex] [--claude /path/to/claude] [--finder] | install.py uninstall '
         '| install.py remove-cards | install.py check' + (' [--dev]' if DEV_DATA.is_file() else ''))
EXTENSION_ID = 'imogkchpcnijmneihalmmhncgiodifcb'   # this extension's ID; a fork with its own key changes it
CHAIN = ('Library', 'Application Support', 'Google', 'Chrome', 'NativeMessagingHosts')   # the manifest's folders
APP_CODEX = ('/Applications/Codex.app/Contents/Resources/codex',            # OpenAI's troubleshooting page
             '/Applications/ChatGPT.app/Contents/Resources/codex-cli')       # a folder with a manifest
APP_MANIFEST = 'codex-package.json'
APP_MANIFEST_MAX = 64 * 1024
CLAUDE_HOME_BIN = ('.local', 'bin', 'claude')                     # looked for when no claude is on the PATH
QUESTION = 'Are you sure you want to remove all cards?'
NEITHER = ("install rule: no Codex was found on this Terminal's PATH, and this version makes cards with Codex only. "
           'Install Codex and log it in with ChatGPT, then run python3 host/install.py install again, or give its path '
           'with --codex /path/to/codex')   # Codex only
OFF_NOTHING = 'nothing to do while this version does not offer it'   # every off WARN
NEEDS_TERMINAL = ('remove-cards needs Terminal: run python3 host/install.py remove-cards there and type yes. Nothing was '
                  'removed.')


def manifest_path():
    return pathlib.Path.home() / 'Library' / 'Application Support' / 'Google' / 'Chrome' / 'NativeMessagingHosts' / f'{NAME}.json'


def manifest_bytes(extension_id):
    doc = {'name': NAME, 'description': 'Armchair Tracer bridge', 'path': str(HOST),
           'type': 'stdio', 'allowed_origins': [f'chrome-extension://{extension_id}/']}
    return (json.dumps(doc, indent=1) + '\n').encode('utf-8')


def key_id(manifest=None):
    """The extension ID from the manifest's own "key", or ValueError. Strict: one line of standard base64 that
    decodes with validate=True and encodes back to exactly the same text, DER (a SEQUENCE); the ID is the first 32 hex
    digits of the SHA-256 of those bytes, 0-f written as a-p (Chromium's ID rule for a key)."""
    try:
        doc = json.loads(pathlib.Path(manifest or EXTENSION / 'manifest.json').read_bytes())
    except (OSError, ValueError):
        doc = None
    key = doc.get('key') if isinstance(doc, dict) else None
    if not (isinstance(key, str) and BASE64.fullmatch(key) and len(key) % 4 == 0):
        raise ValueError('key rule: extension/manifest.json has no "key" in one line of standard base64')
    der = base64.b64decode(key, validate=True)
    if base64.b64encode(der).decode('ascii') != key or der[:1] != b'\x30' or not _der_length_ok(der):
        raise ValueError('key rule: extension/manifest.json "key" is not the base64 of a DER public key')
    got = ''.join('abcdefghijklmnop'[int(c, 16)] for c in hashlib.sha256(der).hexdigest()[:32])
    if got != EXTENSION_ID:                              # a changed key gives another ID
        raise ValueError(f'key rule: the key in extension/manifest.json is not this extension\'s key (it gives the ID '
                         f'{got}, not {EXTENSION_ID}); get the folder again')
    return got


def _der_length_ok(der):
    """The outer SEQUENCE's length field equals the bytes that follow it (a cut or extended key fails)."""
    if len(der) < 2:
        return False
    n = der[1]
    if n < 0x80:
        return 2 + n == len(der)
    k = n & 0x7f
    if not 1 <= k <= 4 or len(der) < 2 + k:
        return False
    return 2 + k + int.from_bytes(der[2:2 + k], 'big') == len(der)


def _executable(p):
    return os.path.isfile(p) and os.access(p, os.X_OK)


def _on_path(name, path_value):
    """The first executable `name` in the absolute folders of a PATH value, as written (never resolved), or None."""
    for d in (path_value or '').split(os.pathsep):
        if d and os.path.isabs(d) and _executable(os.path.join(d, name)):
            return os.path.normpath(os.path.join(d, name))
    return None


def _interpreter(cmd):
    """What a script's first line needs: ('env', NAME) for #!/usr/bin/env NAME, ('path', P) for #!P, else None."""
    try:
        with open(cmd, 'rb') as f:
            line = f.readline(256)
    except OSError:
        return None
    words = line[2:].decode('utf-8', 'replace').split() if line.startswith(b'#!') else []
    if not words:
        return None
    if words[0] == '/usr/bin/env':
        names = [w for w in words[1:] if not w.startswith('-')]
        return ('env', names[0]) if names else None
    return 'path', words[0]


def app_manifest(folder):
    """(the program the ChatGPT app's codex-cli folder names, the manifest's version or None), or
    (None, why) when the folder does not hold the recorded shape. Read safely: the manifest is opened without following
    a link, a regular file of at most 64 KiB of UTF-8 JSON without duplicate keys, an object with layoutVersion the
    integer 1 and variant exactly "codex"; entrypoint a relative path in its normal form with no empty, ".", ".." or
    NUL part; the program <folder>/<entrypoint> as written, an executable regular file whose real path lies inside the
    real path of the folder. Nothing is started."""
    f = os.path.join(folder, APP_MANIFEST)
    try:
        fd = os.open(f, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
    except OSError:
        return None, 'its manifest cannot be opened (missing, or a link)'
    with os.fdopen(fd, 'rb') as fh:
        st = os.fstat(fh.fileno())
        raw = fh.read(APP_MANIFEST_MAX + 1) if stat_regular(st) else None
    if raw is None or len(raw) > APP_MANIFEST_MAX:
        return None, 'its manifest is not a regular file of at most 64 KiB'
    try:
        doc = json.loads(raw.decode('utf-8'), object_pairs_hook=user_config._unique)
    except ValueError:
        return None, 'its manifest is not valid JSON'
    e = doc.get('entrypoint') if isinstance(doc, dict) else None
    if not (isinstance(doc, dict) and type(doc.get('layoutVersion')) is int and doc['layoutVersion'] == 1
            and doc.get('variant') == 'codex' and isinstance(e, str) and e and '\x00' not in e
            and not os.path.isabs(e) and os.path.normpath(e) == e and all(x not in ('', '.', '..') for x in e.split('/'))):
        return None, 'its manifest is not of the shape this installer knows (layoutVersion 1, variant codex, a relative entrypoint)'
    p = os.path.join(folder, e)
    inside = os.path.realpath(p).startswith(os.path.realpath(folder).rstrip('/') + '/')
    if not (inside and os.path.isfile(p) and _executable(p)):
        return None, "its manifest's entrypoint is not an executable file inside the folder"
    v = doc.get('version')
    return p, (v if isinstance(v, str) and 0 < len(v) <= 40 and v.isprintable() else None)


def stat_regular(st):
    import stat
    return stat.S_ISREG(st.st_mode)


def _app_places():
    return os.environ['PMC_CODEX_APPS'].split(os.pathsep) if 'PMC_CODEX_APPS' in os.environ else APP_CODEX


def app_codex():
    """The Codex app's own Codex when it is an executable file (the first of APP_CODEX), else None. Tests set
    PMC_CODEX_APPS (paths separated by ':') to scratch bundles; an empty value means none. A place that
    is a folder is the ChatGPT app's codex-cli folder, read by app_manifest()."""
    return next((a[0] for a in app_codexes() if a[0]), None)


def app_codexes():
    """[(program or None, which app, the manifest's version or why it is not offered)] for each place."""
    out = []
    for p in _app_places():
        if not (p and os.path.isabs(p)):
            continue
        if os.path.isdir(p) and not os.path.islink(p):
            prog, said = app_manifest(p)
            out.append((prog, 'the ChatGPT app', said))
        elif _executable(p):
            out.append((p, 'the Codex app', None))
    return out


def _app_note(program):
    """For a recorded Codex inside the ChatGPT app's codex-cli folder, what its manifest says."""
    for p in _app_places():
        if p and os.path.isdir(p) and program.startswith(p.rstrip('/') + '/'):
            prog, said = app_manifest(p)
            if prog == program:
                return f"; the ChatGPT app's manifest names it as version {said}" if said else ''
    return ''


def _quoted(p):
    return '"' + p.replace('\\', '\\\\').replace('"', '\\"') + '"'


def find_codex(given, path_value, ask=None):
    """--codex as given (made absolute, a link kept), else the first `codex` on the Terminal's PATH. With
    none there and the Codex app's own Codex present, the refusal names the exact command; `ask` (the double-click
    file's question, answered on a terminal) may take the app's Codex instead."""
    if given is not None:
        p = os.path.abspath(given)
        if not _executable(p):
            raise ValueError(f'codex rule: {p} is not an executable file; give the Codex program with --codex /path/to/codex')
        return p
    p = _on_path('codex', path_value)
    if p is None:
        found = next((a for a in app_codexes() if a[0]), None)
        app, which = (found[0], found[1]) if found else (None, None)
        if app and ask is not None and ask(f'Use the Codex inside {which} ({app})? yes/no: '):
            return app
        if app:
            raise ValueError(f"codex rule: no codex on this Terminal's PATH. {which[0].upper() + which[1:]} has its own "
                             f'Codex at {app}; to use it, run: python3 host/install.py install --codex {_quoted(app)}')
        bad = next((a for a in app_codexes() if not a[0]), None)
        if bad:
            raise ValueError(f"codex rule: no codex on this Terminal's PATH. Found {bad[1]}'s Codex folder but could not "
                             f'read its manifest ({bad[2]}), so it is not offered; install Codex and log it in with '
                             f'ChatGPT, then {AGAIN}, or give its path with --codex /path/to/codex')
        raise ValueError("codex rule: no codex on this Terminal's PATH; install Codex and log it in with ChatGPT, then "
                         f'{AGAIN}, or give its path with --codex /path/to/codex')
    return p


def find_claude(given, path_value):
    """--claude as given (made absolute, a link kept), else the first `claude` on the Terminal's PATH,
    else ~/.local/bin/claude when executable; None when there is none (the host never searches PATH later)."""
    if given is not None:
        p = os.path.abspath(given)
        if not _executable(p):
            raise ValueError(f'claude rule: {p} is not an executable file; give the Claude Code program with --claude '
                             '/path/to/claude')
        return p
    p = _on_path('claude', path_value)
    if p is None:
        h = os.path.join(str(pathlib.Path.home()), *CLAUDE_HOME_BIN)
        p = h if _executable(h) else None
    return p


def find_node(codex, path_value, what='codex'):
    """The Node a `#!/usr/bin/env node` Codex needs (the first on the Terminal's PATH), else None. Any other
    interpreter must be in the system folders (or be an absolute, executable path). The same for Claude Code
    (`what`)."""
    need = _interpreter(codex)
    if need is None:
        return None
    kind, name = need
    if kind == 'path':
        if not _executable(name):
            raise ValueError(f'{what} rule: {codex} needs {name}, which is not executable')
        return None
    if name == 'node':
        p = _on_path('node', path_value)
        if p is None:
            raise ValueError(f"{what} rule: {codex} needs node, which is on none of this Terminal's PATH folders; install "
                             f'Node or give another {"Codex" if what == "codex" else "Claude Code"} with --{what}, then '
                             f'{AGAIN}')
        return p
    if _on_path(name, os.pathsep.join(SYSTEM_PATH)) is None:
        raise ValueError(f'{what} rule: {codex} needs {name}, which is in none of {":".join(SYSTEM_PATH)}')
    return None


def _seen(argv, folders, pattern):
    """What a program says with --version (one line matching pattern), or None; started like the host starts it."""
    import codex_check
    env = {'PATH': os.pathsep.join(list(folders) + [f for f in SYSTEM_PATH if f not in folders]),
           'HOME': str(pathlib.Path.home())}
    text, _ = codex_check._probe(argv, env, 30)
    line = text.strip() if isinstance(text, str) else ''
    return line if pattern.fullmatch(line) else None


def _folders(path, folder_mode=0o777):
    """Make the missing folders above path one at a time; the ones this call made, as paths (outermost first)."""
    made, missing = [], []
    for p in [path.parent, *path.parent.parents]:
        if os.path.lexists(p):
            break
        missing.append(p)
    for p in reversed(missing):
        p.mkdir(mode=folder_mode)
        made.append(p)
    return made


def _put(path, data, mode, folder_mode=0o777, made=None):
    """Write one file through a fresh temporary file of its own (O_EXCL); 'installed', 'updated' or 'unchanged'.
    The folders it had to make are added to `made`."""
    if path.is_file() and not path.is_symlink() and path.read_bytes() == data and path.stat().st_mode & 0o777 == mode:
        return f'unchanged: {path}'
    existed = path.exists() or path.is_symlink()
    created = _folders(path, folder_mode)
    if made is not None:
        made.extend(created)
    fd, tmp = tempfile.mkstemp(prefix=f'.{path.name}.', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        if os.path.lexists(tmp):
            os.unlink(tmp)
        raise
    return f"{'updated' if existed else 'installed'}: {path}"


def footprint_path():
    return user_config.path().parent / 'footprint.json'


def _chain():
    """The fixed chain of folders above the manifest, outermost first (only these can ever be recorded)."""
    home, out = pathlib.Path.home(), []
    for name in CHAIN:
        out.append((out[-1] if out else home) / name)
    return out


def read_footprint():
    """(the chain folders install made, whether it replaced another folder's manifest) from footprint.json;
    anything unreadable or not of the fixed chain gives ([], False): uninstall then removes no folder of Chrome's."""
    try:
        doc = json.loads(footprint_path().read_bytes()) if not footprint_path().is_symlink() else None
    except (OSError, ValueError):
        doc = None
    chain = [str(p) for p in _chain()]
    if not (isinstance(doc, dict) and set(doc) == {'v', 'made', 'replaced'} and doc['v'] == 1
            and isinstance(doc['made'], list) and all(x in chain for x in doc['made']) and type(doc['replaced']) is bool):
        return [], False
    return [pathlib.Path(x) for x in chain if x in doc['made']], doc['replaced']


def _manifest_host(path):
    """The host a manifest of this name starts (its "path"), or None when it is not a readable regular manifest."""
    try:
        doc = json.loads(path.read_bytes()) if path.is_file() and not path.is_symlink() else None
    except (OSError, ValueError):
        doc = None
    return doc.get('path') if isinstance(doc, dict) and isinstance(doc.get('path'), str) else None


def install(codex=None, path_value=None, ask=None, claude=None):
    """Check everything first, then write the manifest for the key's ID and this user's install record.
    And what this install created (footprint.json); the app's Codex mentioned or offered.
    At least one card harness, Codex or Claude Code; each one found is recorded."""
    extension_id = key_id()
    if not (HOST.is_absolute() and HOST.is_file() and os.access(HOST, os.X_OK)):
        raise ValueError(f'host rule: {HOST} must be an executable file')
    path_value = os.environ.get('PATH', '') if path_value is None else path_value
    cl = find_claude(claude, path_value)                  # a --claude that is not a program refuses here
    try:
        program = find_codex(codex, path_value, ask)
        missing = None
    except ValueError as e:
        if codex is not None or cl is None:               # an explicit --codex, or nothing at all: refused
            if cl is None and codex is None and str(e).startswith("codex rule: no codex on this Terminal's PATH; install"):
                raise ValueError(NEITHER) from None
            raise
        program, missing = None, str(e)
    node = find_node(program, path_value) if program else None
    try:
        cnode = find_node(cl, path_value, 'claude') if cl else None
    except ValueError:
        if _claude_offered():                         # refused only while Claude Code is offered
            raise
        cnode = None                                  # recorded without its Node; the doctor says so in a WARN line
    folders = [os.path.dirname(node)] if node else []
    cfolders = [os.path.dirname(cnode)] if cnode else []
    seen = {'codex': _seen([program, '--version'], folders, CODEX_VERSION) if program else None,
            'node': _seen([node, '--version'], folders, NODE_VERSION) if node else None}
    if cl is None:                                        # Codex only keeps version 1 (a v0.7d host reads it)
        record = {'v': 1, 'codex': program, 'node': node, 'seen': seen}
    else:
        record = {'v': user_config.VERSION, 'codex': program, 'node': node, 'claude': cl, 'claude_node': cnode,
                  'seen': dict(seen, claude=_seen([cl, '--version'], cfolders, CLAUDE_VERSION),
                               claude_node=_seen([cnode, '--version'], cfolders, NODE_VERSION) if cnode else None)}
    old, was = read_footprint()
    other = _manifest_host(manifest_path())
    replaced = other is not None and other != str(HOST)
    made = []
    out = [_put(manifest_path(), manifest_bytes(extension_id), 0o644, made=made)]
    out.append(_put(user_config.path(), (json.dumps(record, indent=1) + '\n').encode('utf-8'), 0o600, 0o700, made=made))
    chain = [str(p) for p in _chain()]
    keep = [str(p) for p in old] + [str(p) for p in made if str(p) in chain]
    fp = {'v': 1, 'made': [x for x in chain if x in keep], 'replaced': replaced or was}
    out.append(f'codex: {program}' + (f' (with node {node})' if node else '') if program
               else f'codex: not recorded ({missing})')
    if cl:                                               # the doctor names a harness not recorded
        out.append(f'claude: {cl}' + (f' (with node {cnode})' if cnode else '') + f' (Claude Code; {_claude_state()})')
    out.append(f'extension ID: {extension_id} (chrome://extensions shows the same ID for {PRODUCT})')
    out.append(_put(footprint_path(), (json.dumps(fp, indent=1) + '\n').encode('utf-8'), 0o600, 0o700)
               + ' (what install created, so that uninstall removes exactly that)')
    if replaced:
        out.append(f"replaced: the manifest started another folder's host ({other}); it now starts {HOST}")
    found = next((a for a in app_codexes() if a[0]), None)
    if found and found[0] != program and program:
        out.append(f'note: {found[1]} has its own Codex at {found[0]}; to use it instead, run: python3 host/install.py '
                   f'install --codex {_quoted(found[0])}')
    return out


def _claude_offered():
    """True only when host/harnesses.json's Claude Code entry is offered ("offered": true)."""
    import bridge
    try:
        e = bridge.raw_harnesses().get('claude')
    except ValueError:
        return False
    return isinstance(e, dict) and e.get('offered') is True


def _claude_state():
    """What install says of a recorded Claude Code, from host/harnesses.json's entry as written:
    offered, or not offered with the entry's own reason."""
    import bridge
    try:
        e = bridge.raw_harnesses().get('claude')
    except ValueError:
        e = None
    if not isinstance(e, dict):
        return 'host/harnesses.json has no Claude Code entry'
    return 'the panel offers it' if e.get('offered') is True else f'not offered in this version: {bridge.off_reason(e)}'


def _cards():
    """(card folders, other entries) under runs/bridge and runs/propose: a card folder is a real folder (never a
    link) named by a host token that holds a request.json; anything else is another entry, never removed."""
    import bridge
    cards, other = [], []
    for root in (bridge.runs(), bridge.proposals()):
        if not root.is_dir() or root.is_symlink():
            continue
        for e in sorted(root.iterdir()):
            r = e / 'request.json'
            ok = (bridge.TOKEN.fullmatch(e.name) and e.is_dir() and not e.is_symlink() and r.is_file()
                  and not r.is_symlink())
            (cards if ok else other).append(e)
    return cards, other


def _running_cards():
    """The cards whose worker or card agent still runs (identified by pid and start time)."""
    import bridge
    n = 0
    for d in _cards()[0]:
        if isinstance(bridge._read(d / 'final.json'), dict):
            continue
        w, _ = bridge._worker(d)
        if w is not None or bridge._orphan(d) is not None:
            n += 1
    return n


def uninstall():
    """Exactly what install wrote and the folders it made, each with its own line, then
    what is left and the way back. Safe to run twice."""
    import bridge
    out = []
    manifest, record, foot, settings = manifest_path(), user_config.path(), footprint_path(), user_config.settings_path()
    made, replaced = read_footprint()
    other = _manifest_host(manifest)
    elsewhere = other is not None and other != str(HOST)    # the bridge now runs from another folder
    there = _folder_of(other) if elsewhere else None        # that folder, as the manifest names it
    if not os.path.lexists(manifest):
        out.append(f'nothing to remove: {manifest}')
    elif other == str(HOST):
        manifest.unlink()
        out.append(f'removed: {manifest}')
    elif other is not None:
        out.append(f"left: {manifest}: it starts another folder's host ({other})")
    else:
        out.append(f'left: {manifest}: it is not a manifest install wrote')
    for f in (record, foot, settings):
        if elsewhere and os.path.lexists(f):          # that folder's install uses them: left, and said
            out.append(f'left: {f}: the bridge now runs from another folder ({there}), whose install uses it')
        elif f.is_symlink() or f.is_file():
            f.unlink()
            out.append(f'removed: {f}')
        elif os.path.lexists(f):
            out.append(f'left: {f}: it is not a file')
        elif f == record:
            out.append(f'nothing to remove: {f}')
    folder = record.parent
    if folder.is_dir() and not folder.is_symlink():
        rest = sorted(p.name for p in folder.iterdir())
        if rest:
            out.append(f'left: {folder}: it still holds {", ".join(rest)}')
        else:
            folder.rmdir()
            out.append(f'removed: {folder}')
    for f in reversed(made):                        # deepest first; only when empty
        if f.is_dir() and not f.is_symlink():
            if any(f.iterdir()):
                out.append(f'left: {f}: it is not empty')
            else:
                f.rmdir()
                out.append(f'removed: {f}')
    cards, _ = _cards()
    if elsewhere:                                   # nothing of this folder's was removed; say how to finish
        out.append(_elsewhere_next(other, there))
    else:
        out.append(f'Next: in Chrome, open chrome://extensions and press Remove on {PRODUCT}.')
    out.append(f'Left as they are: this folder ({bridge.ROOT}) and your cards in {bridge.ROOT / "runs"} '
               f'({len(cards)} card{"" if len(cards) == 1 else "s"} in runs/bridge and runs/propose). To remove the cards: '
               'python3 host/install.py remove-cards')
    if replaced and not elsewhere:                  # only when this uninstall removed the manifest
        out.append("The manifest install replaced (it started another folder's host) was not restored: run install in "
                   'that folder to restore it.')
    running = _running_cards()
    if running:
        out.append(f'{running} card{" is" if running == 1 else "s are"} still running; '
                   f'{"it" if running == 1 else "they"} will finish.')
    out.append('The way back: python3 host/install.py install')
    return out


def _folder_of(host):
    """The folder a manifest's host lies in (<folder>/host/native_host.py), else the path as written."""
    if isinstance(host, str) and os.path.isabs(host) and host.endswith('/host/native_host.py'):
        return os.path.dirname(os.path.dirname(host))
    return host


def _elsewhere_next(other, there):
    """The one line after an uninstall that removed nothing because the bridge runs from another folder."""
    if isinstance(other, str) and os.path.isabs(other) and os.path.isfile(os.path.join(there, 'host', 'install.py')):
        return (f'Nothing was removed: the bridge runs from {there}. To remove it, run uninstall from that folder: '
                f'python3 {_quoted(os.path.join(there, "host", "install.py"))} uninstall')
    return (f'Nothing was removed: the bridge\'s manifest names {other}, which is not an installed folder. To remove the '
            'bridge, run python3 host/install.py install in this folder, then python3 host/install.py uninstall')


def uninstall_code(lines):
    """1 when the uninstall removed nothing because the bridge runs from another folder, else 0."""
    return 1 if any(x.startswith('Nothing was removed:') for x in lines) else 0


def remove_cards(answer):
    """Name the folder and the number of cards, ask once, and on exactly "yes" remove the card run
    folders only. `answer(prompt)` reads one line (None at the end of input). Returns (lines, exit code)."""
    import bridge
    runs = bridge.ROOT / 'runs'
    if runs.is_symlink():                               # never follow a planted link
        return [f'{runs} is a link, not the folder the cards are made in: nothing was removed.'], 1
    cards, other = _cards()
    if not cards:
        return [f'No cards to remove in {runs}/bridge or {runs}/propose.'], 0
    running = _running_cards()
    if running:
        return [f'{running} card{" is" if running == 1 else "s are"} still running: stop {"it" if running == 1 else "them"} '
                'or wait. Nothing was removed.'], 1
    n_b = sum(c.parent == bridge.runs() for c in cards)
    head = [f'{len(cards)} card{"" if len(cards) == 1 else "s"} in {runs}: {n_b} in runs/bridge, {len(cards) - n_b} in '
            'runs/propose. Their run folders hold the only copy of each card and of the pages it saved; copy any card '
            'you want to keep first. runs/transcribe and anything else are not touched.']
    got = answer('\n'.join(head) + f'\n{QUESTION} Type yes to remove them: ')    # the question after what it removes
    if got is NEEDS_TERMINAL:
        return [NEEDS_TERMINAL], 1
    if got != 'yes':
        return ['Nothing was removed.'], 0
    import shutil
    out = []
    for c in cards:
        shutil.rmtree(c)
        out.append(f'removed: {c}')
    out += [f'left: {e}: not a card folder' for e in other]
    out.append(f'removed {len(cards)} card{"" if len(cards) == 1 else "s"}')
    return out, 0


def _manifest_item():
    path = manifest_path()
    try:
        extension_id = key_id()
    except ValueError as e:
        return False, f'manifest: {e}; get the folder again'
    origin = f'chrome-extension://{extension_id}/'
    if not (path.exists() or path.is_symlink()):
        return False, f'manifest: none at {path}; {INSTALL}'
    try:
        doc = json.loads(path.read_bytes()) if path.is_file() and not path.is_symlink() else None
    except ValueError:
        doc = None
    if not isinstance(doc, dict) or doc.get('name') != NAME or doc.get('type') != 'stdio':
        return False, f'manifest: {path} is not a regular {NAME} stdio manifest; {AGAIN}'
    if doc.get('path') != str(HOST):
        return False, f"manifest: {path} starts {doc.get('path')!r}, not this host {HOST}; {AGAIN}"
    if doc.get('allowed_origins') != [origin]:
        return False, (f"manifest: {path} allows {doc.get('allowed_origins')!r}, but this extension's ID is "
                       f'{extension_id} (from the key in extension/manifest.json); {AGAIN}')
    return True, f'manifest: {path} starts {HOST} for {origin}'


def _old_item(home=None):
    """An install made before the rename, read only: (None, its WARN line) when its manifest or its record
    folder is still there, else None (no line). It is never changed or removed here; the line names the one command
    that removes it (that folder's own uninstall) or, when that folder is gone, says the file does nothing."""
    h = pathlib.Path(home or pathlib.Path.home())
    manifest = h.joinpath(*CHAIN) / f'{OLD_NAME}.json'
    folder = h / 'Library' / 'Application Support' / user_config.OLD_FOLDER
    head = f'older version: {OLD_PRODUCT} (this product before 0.8) '
    if os.path.lexists(manifest):
        host = _manifest_host(manifest)
        there = _folder_of(host)
        prog = os.path.join(there, 'host', 'install.py') if isinstance(there, str) and os.path.isabs(there) else None
        if prog and os.path.isfile(prog):
            return None, (f'{head}is still installed: {manifest} starts {host}. This install never removes another '
                          f'program\'s files. To remove it, run: python3 {_quoted(prog)} uninstall')
        return None, (f'{head}left its bridge file {manifest}, whose folder is gone, so it does nothing; this install '
                      'never removes it. You may delete that file yourself.')
    if os.path.lexists(folder):
        return None, (f'{head}left its folder {folder}; this install does not use or remove it. You may delete it '
                      'yourself once you no longer need it.')
    return None


def _python_item(folders=SYSTEM_PATH):
    """The python3 that the host's first line finds under Chrome's minimal PATH, and its version (3.9 or
    newer), whatever Python runs this installer."""
    import codex_check
    where = ':'.join(folders)
    fix = "install Apple's Command Line Tools (xcode-select --install), then run this check again"
    p = _on_path('python3', where)
    if p is None:
        return False, f'python: no python3 in {where}, where Chrome looks; {fix}'
    text, why = codex_check._probe([p, '--version'], {'PATH': where, 'HOME': str(pathlib.Path.home())}, 30)
    m = re.fullmatch(r'Python ([0-9]+)\.([0-9]+)\.([0-9]+)', (text or '').strip())
    if m is None:
        return False, f'python: {p} did not give its version ({why or "unexpected output"}); {fix}'
    version = '.'.join(m.groups())
    if (int(m.group(1)), int(m.group(2))) < (3, 9):
        return False, f'python: {p} is Python {version}; the host needs Python 3.9 or newer: {fix}'
    return True, f'python: {p} is Python {version} (the python3 that Chrome finds in {where})'


def _folder_item(home=None):
    """A warning (never a failure) when the folder lies inside Desktop, Documents or Downloads.
    each folder above this one is compared with the three by the file system (samefile), whatever the letter case,
    links or accents of the path."""
    root = os.path.realpath(HERE.parent)
    h = os.path.realpath(str(home or pathlib.Path.home()))
    above = [root] + [str(p) for p in pathlib.Path(root).parents]
    for name in PROTECTED:
        d = os.path.join(h, name)
        if os.path.isdir(d) and any(_same(a, d) for a in above):
            return None, (f'folder: {root} is inside {name}, where macOS may stop a program started by Chrome from '
                          f'reading; move the folder elsewhere in your home folder, then {AGAIN}')
    return True, f'folder: {root} is outside Desktop, Documents and Downloads'


def _same(a, b):
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _host_item(env):
    msg = b'{"type": "config"}'
    fix = f'check that {HOST} is executable (chmod +x host/native_host.py), then {AGAIN}'
    try:
        p = subprocess.run([str(HOST)], input=struct.pack('=I', len(msg)) + msg, capture_output=True, env=env, timeout=30)
        (n,) = struct.unpack('=I', p.stdout[:4])
        reply = json.loads(p.stdout[4:4 + n])
    except Exception as e:
        return False, f'host: {HOST} did not answer a config message ({type(e).__name__}); {fix}'
    if p.returncode != 0 or not isinstance(reply, dict) or reply.get('type') != 'config':
        return False, f'host: {HOST} did not answer a config message (exit {p.returncode}, reply {reply!r}); {fix}'
    return True, (f"host: {HOST} starts with PATH={env['PATH']} and answers config "
                  f"(harnesses {', '.join(reply.get('harnesses') or []) or 'none'}; default {reply.get('default')})")


def _harness_item(bridge, name, entry):
    cmd = entry['cmd'][0]
    if bridge.command_problem(entry):
        return False, f'harness {name}: {cmd} not found or not executable'
    need = _interpreter(cmd)
    if need and need[0] == 'env':
        folders = bridge.harness_env(entry)['PATH'].split(os.pathsep)
        found = [f for f in folders if os.path.isfile(os.path.join(f, need[1])) and os.access(os.path.join(f, need[1]), os.X_OK)]
        if not found:
            return False, f"harness {name}: {cmd} needs {need[1]}, which is in none of {':'.join(folders)}"
        return True, f'harness {name}: {cmd} is executable; {need[1]} found in {found[0]}'
    if need and not (os.path.isfile(need[1]) and os.access(need[1], os.X_OK)):
        return False, f'harness {name}: {cmd} needs {need[1]}, which is not executable'
    return True, f'harness {name}: {cmd} is executable'


def _unset(entry):
    """A harness (Codex or Claude Code) whose placeholders could not be filled (not recorded at install, or no valid
    install record): its off reason says why."""
    return entry.get(user_config.ROLE) in ('codex', 'claude') and entry['cmd'][0] in user_config.PROGRAMS


def _harness_items(bridge):
    """One item per harness; each line ends with the full PATH the harness gets, a FAIL line then with its next
    step. An entry that is configured but not offered names itself as off, with its reason."""
    cfg, names = bridge.harnesses()
    raw = bridge.raw_harnesses()
    for key in [k for k in cfg if not k.startswith('_') and k not in names]:
        yield False, f'harness {key}: entry needs cmd (a list of strings) and path (a list of absolute folders); fix it in host/harnesses.json'
    some = any(not _unset(cfg[n]) and not bridge.off_reason(cfg[n]) for n in names)   # one *offered*
    for name in names:
        if _unset(cfg[name]):
            r = raw.get(name)
            if isinstance(r, dict) and r.get('offered') is not True:    # off in this version anyway
                yield None, f'harness {name} (off: {bridge.off_reason(r)}): not set up for this user; {OFF_NOTHING}'
                continue
            yield (None if some else False), f'harness {name}: {bridge.off_reason(cfg[name])}'
            continue
        ok, text = _harness_item(bridge, name, cfg[name])
        why = bridge.off_reason(cfg[name])
        if why:
            text = text.replace(f'harness {name}:', f'harness {name} (off: {why}):', 1)
            ok = None if ok is False else ok        # a harness this version does not offer never FAILs
        fix = AGAIN if cfg[name].get(user_config.ROLE) in ('codex', 'claude') else 'fix its entry in host/harnesses.json'
        if why and ok is None:                      # no next step for a harness this version does not offer
            fix = OFF_NOTHING
        yield ok, f"{text}; search path: {bridge.harness_env(cfg[name])['PATH']}" + ('' if ok else f'; {fix}')


NEXT = {'config': AGAIN, 'missing': AGAIN,
        'version unknown': f'check that this program runs in Terminal (with --version), then {AGAIN}',
        'catalogue unknown': 'log Codex in with ChatGPT in Terminal (codex login), then run this check again',
        'model missing': f'update Codex to a version whose catalogue lists this model, then {AGAIN}',
        'version differs': f'install the version this configuration requires, then {AGAIN}',
        'version older': f'update Claude Code (claude update), then {AGAIN}'}


def _codex_items(bridge):
    """One item per Codex harness (by its role, or running "_codex".bin under any name)."""
    import codex_check
    cfg, names = bridge.harnesses()
    raw = cfg.get('_codex') if isinstance(cfg.get('_codex'), dict) else None
    for name in names:
        if not codex_check.is_codex(cfg[name], raw) or _unset(cfg[name]):
            continue
        why = codex_check.config_problem(cfg, name)
        if why:
            yield False, f'codex {name}: {why}; {AGAIN}'
            continue
        r = codex_check.check(cfg[name], cfg)
        seen = r['observed_version'] or 'not known'
        text = (f"codex {name}: {r['bin']}, version {seen} (expected {r['expected_version']}), model {r['model']} "
                + {True: 'in the catalogue', False: 'not in the catalogue', None: 'not checked'}[r['model_present']]
                + _app_note(r['bin']))
        ok = None if r['ok'] and r['class'] in ('default gone', 'version differs') else r['ok']   # WARN
        yield ok, text + ('' if r['class'] == 'ok' else f"; {r['reason']}") + ('' if r['ok'] else f"; {NEXT[str(r['class'])]}")


def _claude_items(bridge):
    """One item per Claude Code harness: the program, the version and the one the escape test ran on
    (newer: a WARN; older or unknown: a FAIL); models are not checked (no list command)."""
    import claude_check
    cfg, names = bridge.harnesses()
    raw = bridge.raw_harnesses()
    for name in names:
        if not claude_check.is_claude(cfg[name]) or _unset(cfg[name]):
            continue
        why = claude_check.config_problem(cfg, name, raw.get(name))
        if why:
            off = bridge.off_reason(raw.get(name) if isinstance(raw.get(name), dict) else cfg[name])
            yield (None, f'claude {name}: {why}; {OFF_NOTHING}') if off else (False, f'claude {name}: {why}; get the folder again')
            continue                                # a WARN while not offered
        r = claude_check.check(cfg[name], cfg)
        text = (f"claude {name}: {r['bin']}, version {r['observed_version'] or 'not known'} (escape test ran on "
                f"{r['expected_version']}); models are not checked before a card: Claude Code has no list command")
        ok = None if r['class'] == 'version newer' else r['ok']
        nxt, why = NEXT.get(str(r['class']), AGAIN), str(r['reason'])
        if bridge.off_reason(raw.get(name) if isinstance(raw.get(name), dict) else cfg[name]) and ok is False:
            ok, nxt = None, OFF_NOTHING             # while Claude Code is not offered, a WARN ...
            why = why.removesuffix('; update Claude Code')   # ... whose only next step is OFF_NOTHING
        yield ok, text + ('' if r['class'] == 'ok' else f"; {why}") + ('' if r['ok'] else f"; {nxt}")


def check(dev=False):
    """The doctor: one line per item, PASS, WARN or FAIL in plain words, then a count (a WARN counts as
    passed). Writes nothing. `dev` adds the export checks of a copy with prepared transcripts (the only items that
    read data/; the hashes come from data/prepared-clips.json)."""
    import bridge
    import build_job
    env = {'PATH': os.pathsep.join(bridge.SYSTEM_PATH), 'HOME': str(pathlib.Path.home()), 'PYTHONDONTWRITEBYTECODE': '1'}
    items = [_python_item(), _folder_item(), _manifest_item(), _host_item(env)]
    old = _old_item()                                    # only when an install before 0.8 is still there
    if old:
        items.append(old)
    try:
        items += [*_harness_items(bridge), *_codex_items(bridge), *_claude_items(bridge)]
    except (OSError, ValueError) as e:
        items.append((False, f'harness settings: host/harnesses.json cannot be read ({type(e).__name__}); get the folder again'))
    exports = build_job.prepared(DEV_DATA).get('exports', {}) if dev else {}
    for clip, digest in exports.items():
        f = HERE.parent / 'data' / f'{clip}.turns-v2.json'
        got = hashlib.sha256(f.read_bytes()).hexdigest() if f.is_file() else None
        items.append((got == digest, f'export {clip}: ' + (f'sha256 {digest}' if got == digest else
                      f'{f} is missing' if got is None else f'sha256 {got}, expected {digest}')))
    failed = sum(ok is False for ok, _ in items)
    lines = [{True: 'PASS  ', False: 'FAIL  ', None: 'WARN  '}[ok] + text for ok, text in items]
    return lines + [f'doctor: {len(items) - failed} passed, {failed} failed'], failed


def _ask(prompt):
    """One line from the terminal (the Codex app question, remove-cards' question): None at the end of input.
    only a whole line (ending in a newline) is an answer, and only from a terminal; without one NEEDS_TERMINAL."""
    if not sys.stdin.isatty():
        return NEEDS_TERMINAL
    print(prompt, end='', flush=True)
    line = sys.stdin.readline()
    return line[:-1] if line.endswith('\n') else None


def _install_args(rest):
    """--codex P and --claude P, each at most once, in any order; None when anything else is given."""
    got = {}
    while rest:
        if len(rest) < 2 or rest[0] not in ('--codex', '--claude') or rest[0] in got:
            return None
        got[rest[0]] = rest[1]
        rest = rest[2:]
    return got


def main(argv):
    rest = [a for a in argv[1:] if a != '--finder']
    finder = argv[:1] == ['install'] and argv.count('--finder') == 1
    given = _install_args(rest) if argv[:1] == ['install'] else None
    if argv[:1] == ['install'] and argv.count('--finder') <= 1 and given is not None:
        yes = (lambda q: _ask(q) == 'yes') if finder and sys.stdin.isatty() else None   # asked once, on a terminal
        out = install(given.get('--codex'), ask=yes, claude=given.get('--claude'))
        lines, failed = check()
        print('\n'.join(out + lines))
        sys.exit(1 if failed else 0)
    if argv == ['uninstall']:
        lines = uninstall()
        print('\n'.join(lines))
        sys.exit(uninstall_code(lines))            # 1 when nothing was removed (the bridge runs elsewhere)
    if argv == ['remove-cards']:
        lines, code = remove_cards(_ask)
        print('\n'.join(lines))
        sys.exit(code)
    if argv == ['check'] or (argv == ['check', '--dev'] and DEV_DATA.is_file()):
        lines, failed = check(dev=argv == ['check', '--dev'])
        print('\n'.join(lines))
        sys.exit(1 if failed else 0)
    raise ValueError(USAGE)


if __name__ == '__main__':
    try:
        print(main(sys.argv[1:]))
    except (ValueError, OSError) as e:
        print(e, file=sys.stderr)
        sys.exit(2)
