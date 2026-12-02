#!/usr/bin/env python3
"""This user's install record, and the one place host/harnesses.json's placeholders are filled.

`python3 host/install.py install` writes ~/Library/Application Support/armchair-tracer/install.json, outside the
repository, for this user only (mode 0600; read only when it is at most 64 KiB, a regular file of this
user with no group or other bit, in a folder of this user that nobody else can write, each refused in its own words).
Version 2 records each card harness install found, Codex, Claude Code or both (at least one):
  {"v": 2, "codex": absolute path of the Codex program as found (a link stays a link, never resolved) or null,
   "node": absolute path of the Node a `#!/usr/bin/env node` Codex needs, or null,
   "claude": absolute path of the Claude Code program as found, or null,
   "claude_node": absolute path of the Node a `#!/usr/bin/env node` Claude Code needs, or null,
   "seen": {"codex", "node", "claude", "claude_node": what install saw with --version, or null}}  (for the reader only)
A version 1 record (made by installs before Claude Code could be recorded: {"v": 1, "codex", "node", "seen": {"codex",
"node"}}) is still read: it records no Claude Code, so the Claude entry is off with \"run install again\".
host/harnesses.json marks each harness by its role, never by a file name: "{codex}" is the program of every Codex
command (cmd[0]) and "_codex".bin; "{node_dir}", as an entry of a "path" list, is the folder of the recorded Node (left
out when there is none); "{codex_root}" (the folder above the one holding the recorded program) and "{codex_home}"
(HOME/.codex) appear in the read and deny lists of the proposal and clean-up commands (both off). "{claude}" is
the program of the Claude Code command and "_claude".bin, "{claude_node_dir}" the folder of its Node (left out when
there is none). resolve() fills them from install.json on every message, for the bridge, the doctor and the checks
alike; nothing else in the file is touched, so a configuration without placeholders needs no install.json. An
entry or command whose program is "{codex}" is marked ROLE = "codex", one whose program is "{claude}" ROLE = "claude".
When install.json is missing or invalid, every entry that uses a placeholder is off with the reason, which says to run
install again; when the record is valid but does not hold a usable program for a role (not recorded, or no
longer executable), only the entries of that role are off: the host never searches PATH for a program.
settings.json beside the record holds the third-card warning setting and the viewer's last
choice of harness, model and effort; it is read strictly and written read-modify-write (one key never erases another).
"""
import json
import os
import pathlib
import re
import stat

VERSION = 2
MAX_BYTES = 64 * 1024
CODEX, NODE_DIR, CODEX_ROOT, CODEX_HOME = '{codex}', '{node_dir}', '{codex_root}', '{codex_home}'
CLAUDE, CLAUDE_NODE_DIR = '{claude}', '{claude_node_dir}'
ROLE_TAGS = {'codex': (CODEX, NODE_DIR, CODEX_ROOT, CODEX_HOME), 'claude': (CLAUDE, CLAUDE_NODE_DIR)}
TAGS = ROLE_TAGS['codex'] + ROLE_TAGS['claude']
PROGRAMS = {CODEX: 'codex', CLAUDE: 'claude'}     # cmd[0] placeholder -> ROLE
LABEL = {'codex': 'Codex', 'claude': 'Claude Code'}
DIR_TAGS = (NODE_DIR, CLAUDE_NODE_DIR)            # left out of a path list when there is no such Node
ROLE = '_role'                                   # set on every resolved entry or command whose program is a placeholder
AGAIN = 'run python3 host/install.py install in Terminal'
SETTINGS_MAX = 4096
PLAIN = re.compile(r'[A-Za-z0-9._-]{1,64}')       # a harness, model or effort name as settings keep it
CHOICE_MAX = 8                                    # harnesses remembered at most
FOLDER = 'armchair-tracer'                        # the record folder in ~/Library/Application Support
OLD_FOLDER = 'podcast-mark-card'                  # the folder an install before 0.8 used (never written)
ENV_KEEP = ('HOME', 'USER', 'LOGNAME', 'LANG', 'TMPDIR', 'SHELL')   # every card harness's


def harness_environ(path_value):
    """The allow-list environment of a card harness and of the Codex probes: ENV_KEEP and LC_* from
    this process's environment (what Chrome gave the host), and PATH; no API key, token or other variable passes."""
    return dict({k: v for k, v in os.environ.items() if k in ENV_KEEP or k.startswith('LC_')}, PATH=path_value)


def path(home=None):
    """The per-user file, under this user's HOME."""
    return pathlib.Path(home or pathlib.Path.home()) / 'Library' / 'Application Support' / FOLDER / 'install.json'


def settings_path(home=None):
    """The host's settings file, beside the install record (same folder, same owner and mode rules);
    for every Chrome profile of this Mac user."""
    return path(home).parent / 'settings.json'


def _choice_ok(c):
    """{"harness": NAME (optional), NAME: {"model": M, "effort": E}, ...}, short plain names only."""
    if not isinstance(c, dict) or len(c) > CHOICE_MAX + 1:
        return False
    for k, v in c.items():
        if not (isinstance(k, str) and PLAIN.fullmatch(k)):
            return False
        if k == 'harness':
            if not (isinstance(v, str) and PLAIN.fullmatch(v)):
                return False
        elif not (isinstance(v, dict) and set(v) == {'model', 'effort'}
                  and all(isinstance(x, str) and PLAIN.fullmatch(x) for x in v.values())):
            return False
    return True


def read_settings(home=None):
    """{"quota_warning": bool, "choice": {...}}. Strict: a regular file of this user with no group or
    other bit, in a folder of this user that nobody else can write, at most 4 KiB of JSON without duplicate keys,
    with exactly the keys v (1) and quota_warning (a boolean), and optionally choice (_choice_ok). Anything else, a
    missing file included, means the warning is on and nothing is remembered: the file is never half-read."""
    f = settings_path(home)
    on = {'quota_warning': True, 'choice': {}}
    try:
        st, fs = os.lstat(f), os.lstat(f.parent)
    except OSError:
        return on
    if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077 or st.st_size > SETTINGS_MAX
            or not stat.S_ISDIR(fs.st_mode) or fs.st_uid != os.getuid() or fs.st_mode & 0o022):
        return on
    try:
        doc = json.loads(f.read_bytes().decode('utf-8'), object_pairs_hook=_unique)
    except (OSError, ValueError):
        return on
    if not (isinstance(doc, dict) and set(doc) in ({'v', 'quota_warning'}, {'v', 'quota_warning', 'choice'})
            and doc['v'] == 1 and type(doc['v']) is int and type(doc['quota_warning']) is bool
            and _choice_ok(doc.get('choice', {}))):
        return on
    return {'quota_warning': doc['quota_warning'], 'choice': doc.get('choice', {})}


def write_settings(values, home=None):
    """Read-modify-write of the settings file (what read_settings gives, with `values` put over it),
    written atomically (mode 0600; its folder made 0700 when absent, as install makes it). values: quota_warning
    and/or choice."""
    cur = read_settings(home)
    cur.update({k: v for k, v in values.items() if k in ('quota_warning', 'choice')})
    doc = {'v': 1, 'quota_warning': cur['quota_warning'] is True}
    if _choice_ok(cur.get('choice')) and cur.get('choice'):
        doc['choice'] = cur['choice']
    f = settings_path(home)
    f.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = f.with_name(f'.{f.name}.{os.getpid()}.tmp')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as out:
        out.write(json.dumps(doc) + '\n')
    os.replace(tmp, f)


def _unique(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f'duplicate key {k!r}')
        out[k] = v
    return out


def _program(p):
    """An absolute, normalised path without NUL (a link is fine: it is never resolved)."""
    return isinstance(p, str) and os.path.isabs(p) and '\x00' not in p and os.path.normpath(p) == p


def _seen_ok(seen, keys):
    return (isinstance(seen, dict) and set(seen) == set(keys)
            and all(v is None or (isinstance(v, str) and len(v) <= 80 and v.isprintable()) for v in seen.values()))


def read(home=None):
    """(the record, None) or (None, why it cannot be used, ending with the next step). Strict: a regular file of this
    user that nobody else can write, at most 64 KiB of UTF-8 JSON without duplicate keys, exactly the keys of version 1
    or version 2 above. Whether a recorded program still runs is decided per role (role_problem); a version 1
    record is returned with claude and claude_node null."""
    f = path(home)
    try:
        st = os.lstat(f)
    except FileNotFoundError:
        return None, f'Codex is not set up for this user ({f} is missing): {AGAIN}'
    except OSError as e:
        return None, f'{f} cannot be read ({e.strerror or e}): {AGAIN}'
    if stat.S_ISREG(st.st_mode) and st.st_size > MAX_BYTES:          # each test in its own words
        return None, f'{f} is larger than 64 KiB, so it is not a record install wrote: {AGAIN}'
    if not stat.S_ISREG(st.st_mode):
        return None, f'{f} is not a private file of this user: {AGAIN}'
    if st.st_uid != os.getuid():
        return None, f'{f} belongs to another user: {AGAIN}'
    if st.st_mode & 0o077:
        return None, f'{f} can be read or written by other users (its mode must be 0600): {AGAIN}'
    try:
        fs = os.lstat(f.parent)
    except OSError:
        fs = None
    if fs is None or not stat.S_ISDIR(fs.st_mode) or fs.st_uid != os.getuid() or fs.st_mode & 0o022:
        return None, f'the folder {f.parent} is not private to this user (yours, and nobody else may write in it): {AGAIN}'
    try:
        doc = json.loads(f.read_bytes().decode('utf-8'), object_pairs_hook=_unique)
    except (OSError, ValueError):
        return None, f'{f} is not valid: {AGAIN}'
    opt = lambda k: doc[k] is None or _program(doc[k])
    v1 = (isinstance(doc, dict) and set(doc) == {'v', 'codex', 'node', 'seen'} and type(doc['v']) is int
          and doc['v'] == 1 and _program(doc['codex']) and opt('node') and _seen_ok(doc['seen'], ('codex', 'node')))
    v2 = (isinstance(doc, dict) and set(doc) == {'v', 'codex', 'node', 'claude', 'claude_node', 'seen'}
          and type(doc['v']) is int and doc['v'] == VERSION and all(opt(k) for k in ('codex', 'node', 'claude', 'claude_node'))
          and (doc['codex'] is not None or doc['claude'] is not None)
          and _seen_ok(doc['seen'], ('codex', 'node', 'claude', 'claude_node')))
    if not (v1 or v2):
        return None, f'{f} is not valid: {AGAIN}'
    if v1:
        doc = dict(doc, claude=None, claude_node=None, seen=dict(doc['seen'], claude=None, claude_node=None))
    return doc, None


def role_problem(rec, why, role, home=None):
    """None when the record holds a usable program for this role (and its Node, if any); otherwise why
    the role's entries are off, ending with the next step."""
    label = LABEL[role]
    if rec is None:
        if not os.path.lexists(path(home)) and role != 'codex':
            return f'{label} is not set up for this user ({path(home)} is missing): {AGAIN}'
        return why
    prog, node = (rec.get('codex'), rec.get('node')) if role == 'codex' else (rec.get('claude'), rec.get('claude_node'))
    if prog is None:                    # Codex's next step is to install it; install alone changes nothing
        if role == 'codex':
            return (f'{label} is not set up for this user (install did not find it): install Codex and log it in with '
                    f'ChatGPT, then {AGAIN}')
        return f'{label} is not set up for this user (install did not record it): {AGAIN}'
    for what, p in ((label, prog), ('Node', node)):
        if p is not None and not (os.path.isfile(p) and os.access(p, os.X_OK)):
            return f'the {what} program recorded at install ({p}) is missing or not executable: {AGAIN}'
    return None


def uses(v, tags=TAGS):
    """True if a configuration value holds one of the placeholders anywhere."""
    if isinstance(v, str):
        return any(t in v for t in tags)
    if isinstance(v, list):
        return any(uses(x, tags) for x in v)
    if isinstance(v, dict):
        return any(uses(x, tags) for x in v.values())
    return False


def _marked(v):
    """Every dict whose program (cmd[0]) is "{codex}" or "{claude}" gets ROLE (the entry and its propose/cleanup)."""
    if isinstance(v, dict):
        out = {k: _marked(x) for k, x in v.items()}
        cmd = v.get('cmd')
        if isinstance(cmd, list) and cmd and cmd[0] in PROGRAMS:
            out[ROLE] = PROGRAMS[cmd[0]]
        return out
    if isinstance(v, list):
        return [_marked(x) for x in v]
    return v


def _fill(v, values, absent):
    if isinstance(v, str):
        for tag, x in values.items():
            v = v.replace(tag, x)
        return v
    if isinstance(v, list):
        return [_fill(x, values, absent) for x in v if x not in absent]
    if isinstance(v, dict):
        return {k: _fill(x, values, absent) for k, x in v.items()}
    return v


def resolve(cfg, home=None):
    """(the configuration with its placeholders filled, None), or, when install.json is needed and cannot be used,
    (the configuration with every entry that uses a placeholder off with the reason and no path, the reason).
    Per role, an entry whose role has no usable program in a valid record is off with that role's reason and
    the other role's entries are filled. Only "_codex", "_claude" and the harness entries are read; "_note" and the
    other "_" keys are left as they are."""
    if not isinstance(cfg, dict):
        return cfg, None
    live = [k for k, v in cfg.items() if (k in ('_codex', '_claude') or not k.startswith('_')) and uses(v)]
    if not live:
        return cfg, None
    rec, why = read(home)
    bad = {r: role_problem(rec, why, r, home) for r in ROLE_TAGS}
    out = dict(cfg)
    h = str(pathlib.Path(home or pathlib.Path.home()))
    values, absent = {}, set()
    if rec is not None:
        for tag, node in ((NODE_DIR, rec.get('node')), (CLAUDE_NODE_DIR, rec.get('claude_node'))):
            values[tag] = os.path.dirname(node) if node else ''
            if not node:
                absent.add(tag)
        if rec['codex']:
            values.update({CODEX: rec['codex'], CODEX_ROOT: os.path.dirname(os.path.dirname(rec['codex'])),
                           CODEX_HOME: os.path.join(h, '.codex')})
        if rec.get('claude'):
            values[CLAUDE] = rec['claude']
    for k in live:
        why_k = next((bad[r] for r in ROLE_TAGS if uses(cfg[k], ROLE_TAGS[r]) and bad[r]), None)
        if why_k:
            if not k.startswith('_') and isinstance(cfg[k], dict):
                out[k] = dict(_marked(cfg[k]), offered=False, off_reason=why_k, path=[])
            continue
        out[k] = _fill(_marked(cfg[k]), values, absent)
    return out, why
