#!/usr/bin/env python3
"""Codex health: one resolved Codex configuration, read from host/harnesses.json "_codex", for the doctor and
the overlay's Send and Mark.

"_codex": {"bin": absolute path of the codex command, "version": the version expected (e.g. "0.171.0"),
           "model": the default model (used when the viewer has chosen none, and by the proposal and clean-up
           commands, which pass it with -m), "probe_timeout_s": 1-120,
           optional "require_version": true (a copy made for a live test refuses any other version instead of warning)}
A harness entry is a Codex entry when its cmd[0] is named "codex" or is "_codex".bin; config_problem() refuses one whose
cmd[0] is not exactly "_codex".bin, and the same for its "propose" and "cleanup" commands. A card command
has one of two forms. The choice form (host/harnesses.json ships it) passes exactly one -m whose value is the {model}
placeholder and exactly one -c model_reasoning_effort="{effort}", each placeholder written once and nowhere else (the
viewer's choice, filled by the host after it checked the choice against the listed catalogue). The fixed form (the
older form) passes exactly -m "_codex".model and holds no placeholder; it offers no choice. The propose and cleanup
commands (both off) pass exactly -m "_codex".model.
Codex is recognised by its role, not by a file name: an entry or command whose program is "{codex}"
in host/harnesses.json (marked by user_config.resolve, which fills it from this user's install record) is always a
Codex entry, and so is one that runs "_codex".bin under any name; a program named codex or codex.js still is too.

check(entry, cfg) runs two probes, each with the entry's PATH, no stdin, at most PROBE_BYTES of output and the
timeout:
  BIN --version        -> stdout must be exactly "codex-cli X.Y.Z" (one line); an optional
                          pre-release suffix ("-alpha.13.2") is accepted and the version then differs (a warning);
  BIN debug models     -> stdout must be one JSON object {"models": [...]}; only the entries with
                          visibility "list" count (listed()), in their priority order, each with its efforts minus
                          "ultra"; the model is present only when a listed slug equals it exactly.
It never starts a model turn, never installs or repairs anything and never reads or changes the login. Nothing of the
catalogue's text is kept: only slug, display name and efforts leave this module. Result:
  {"ok": bool, "class": "ok" | "version differs" | "default gone" | "config" | "missing" | "version unknown" |
   "model missing" | "catalogue unknown", "bin", "expected_version", "observed_version", "model", "model_present",
   "models": [listed...] or None, "reason"}
ok is false for every class except "ok", "version differs" and "default gone" (they only warn; "default gone": the
default model is no longer listed, so the first listed model is used). The caller refuses before any job, token,
request file or worker when ok is false.
"""
import json
import os
import pathlib
import re
import subprocess

HERE = pathlib.Path(__file__).resolve().parent
PROBE_BYTES = 4 * 1024 * 1024
VERSION = re.compile(r'codex-cli ([0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z][0-9A-Za-z.-]{0,39})?)')
SEMVER = re.compile(r'[0-9]+\.[0-9]+\.[0-9]+')
SYSTEM_PATH = ('/usr/bin', '/bin', '/usr/sbin', '/sbin')
NAME = re.compile(r'[A-Za-z0-9._-]{1,64}')                # a model slug or an effort as the host takes it
NEVER = ('ultra', 'ultracode')                            # efforts that delegate to sub-agents, never offered
DISPLAY_MAX = 64
MODEL_PH, EFFORT_PH = '{model}', '{effort}'
EFFORT_ITEM = 'model_reasoning_effort="{effort}"'


def _cfg(root=None):
    import user_config                              # the one resolver of the placeholders
    return user_config.resolve(json.loads(((root or HERE.parent) / 'host' / 'harnesses.json').read_text()))[0]


def settings(cfg):
    """The "_codex" block, or ValueError naming what is wrong with it."""
    c = cfg.get('_codex')
    ok = (isinstance(c, dict) and set(c) <= {'bin', 'version', 'model', 'probe_timeout_s', 'why', 'require_version'}
          and type(c.get('require_version', False)) is bool
          and isinstance(c.get('bin'), str) and os.path.isabs(c['bin'])                  # any file name
          and isinstance(c.get('version'), str) and SEMVER.fullmatch(c['version']) is not None
          and isinstance(c.get('model'), str) and re.fullmatch(r'[A-Za-z0-9._-]{1,80}', c['model']) is not None
          and type(c.get('probe_timeout_s')) is int and 1 <= c['probe_timeout_s'] <= 120)
    if not ok:
        raise ValueError('codex rule: host/harnesses.json "_codex" must give bin (absolute), version (X.Y.Z), model and '
                         'probe_timeout_s (1-120)')
    return c


def is_codex(entry, c=None):
    """By role (user_config.ROLE), or running "_codex".bin (c: the raw "_codex" block), or named so."""
    import user_config
    cmd = entry.get('cmd') if isinstance(entry, dict) else None
    if not (isinstance(cmd, list) and cmd and isinstance(cmd[0], str)):
        return False
    if entry.get(user_config.ROLE) == 'codex':
        return True
    return (pathlib.PurePath(cmd[0]).name in ('codex', 'codex.js')
            or (isinstance(c, dict) and isinstance(c.get('bin'), str) and cmd[0] == c['bin']))


def _model_of(cmd):
    return [cmd[i + 1] for i, x in enumerate(cmd[:-1]) if x in ('-m', '--model')]


def _efforts_of(cmd):
    return [x for x in cmd if isinstance(x, str) and x.startswith('model_reasoning_effort=')]


def choice_form(cmd):
    """True when a card command passes the {model} placeholder (the choice form)."""
    return isinstance(cmd, list) and MODEL_PH in _model_of(cmd)


def config_problem(cfg, name):
    """None when entry `name` (and its propose/cleanup commands) is not Codex or agrees with "_codex"; else the rule.
    The card command passes the viewer's choice ({model}, {effort}); the others the fixed default."""
    entry = cfg.get(name)
    parts = [('', entry)] + [(f'.{k}', entry.get(k)) for k in ('propose', 'cleanup') if isinstance(entry, dict)
                             and isinstance(entry.get(k), dict)]
    raw = cfg.get('_codex') if isinstance(cfg.get('_codex'), dict) else None
    if not any(is_codex(e, raw) for _, e in parts):          # by role or by "_codex".bin, any name
        return None
    try:
        c = settings(cfg)
    except ValueError as e:
        return str(e)
    for where, e in parts:
        if not is_codex(e, c):
            continue
        if e['cmd'][0] != c['bin']:
            return f'codex rule: {name}{where} runs {e["cmd"][0]}, not the configured {c["bin"]}'
        said = ''.join(x for x in e['cmd'] if isinstance(x, str))
        if where == '' and choice_form(e['cmd']):
            efforts = _efforts_of(e['cmd'])
            if (_model_of(e['cmd']) != [MODEL_PH] or efforts != [EFFORT_ITEM]
                    or e['cmd'][e['cmd'].index(EFFORT_ITEM) - 1] != '-c'
                    or said.count(MODEL_PH) != 1 or said.count(EFFORT_PH) != 1):
                return (f'codex rule: {name} must pass exactly -m {MODEL_PH} and -c {EFFORT_ITEM} (the model and effort '
                        'the viewer chose, checked against the catalogue)')
        elif _model_of(e['cmd']) != [c['model']]:
            return f'codex rule: {name}{where} must pass exactly -m {c["model"]}'
        elif MODEL_PH in said or EFFORT_PH in said:
            return (f'codex rule: {name}{where} passes -m {c["model"]}, so it may not hold {MODEL_PH} or {EFFORT_PH} '
                    '(only the card command in the choice form does)')
    return None


def _env(entry):
    """The probes run with the card harness's allow-list environment (user_config.harness_environ)."""
    import user_config
    folders = [f for f in (entry.get('path') or []) if isinstance(f, str)]
    return user_config.harness_environ(os.pathsep.join(folders + [f for f in SYSTEM_PATH if f not in folders]))


def _probe(argv, env, timeout):
    """(stdout text or None, why). Output past PROBE_BYTES or not UTF-8 is unknown output."""
    try:
        p = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env,
                           timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, f'{" ".join(argv[1:])} did not answer within {timeout} s'
    except OSError as e:
        return None, f'{" ".join(argv[1:])} could not start: {e.strerror or e}'
    if p.returncode != 0:
        return None, f'{" ".join(argv[1:])} exited with {p.returncode}'
    if len(p.stdout) > PROBE_BYTES:
        return None, f'{" ".join(argv[1:])} printed more than {PROBE_BYTES} bytes'
    try:
        return p.stdout.decode('utf-8'), None
    except UnicodeDecodeError:
        return None, f'{" ".join(argv[1:])} printed text that is not UTF-8'


def catalogue_ids(text):
    """The model ids (slugs) of a `codex debug models` catalogue, or None when the text is not one."""
    try:
        doc = json.loads(text)
    except ValueError:
        return None
    if not (isinstance(doc, dict) and isinstance(doc.get('models'), list) and doc['models']
            and all(isinstance(m, dict) and isinstance(m.get('slug'), str) for m in doc['models'])):
        return None
    return [m['slug'] for m in doc['models']]


def _plain_display(v, slug):
    return v if isinstance(v, str) and 0 < len(v) <= DISPLAY_MAX and v.isprintable() else slug


def listed(text):
    """The models a catalogue lists for choosing, or None when the text is not a catalogue: entries
    whose visibility is exactly "list", whose slug is a plain name and whose priority is an integer, sorted by
    (priority, slug); each {"id": slug, "name": display name (short and printable, else the slug), "efforts": the
    entry's supported_reasoning_levels efforts in their order, plain names only, without "ultra", "default_effort":
    default_reasoning_level when offered, else the first effort}. An entry left with no effort is dropped. Other keys
    (descriptions, instructions) are never read on. A slug that occurs twice is offered once: its
    first usable entry in the catalogue's own order wins."""
    if catalogue_ids(text) is None:
        return None
    out, seen = [], set()
    for m in json.loads(text)['models']:
        slug, prio, levels = m.get('slug'), m.get('priority'), m.get('supported_reasoning_levels')
        if not (m.get('visibility') == 'list' and NAME.fullmatch(slug) and type(prio) is int and isinstance(levels, list)):
            continue
        if slug in seen:                    # a slug listed twice is offered once, the first entry
            continue
        efforts = [x.get('effort') for x in levels if isinstance(x, dict) and isinstance(x.get('effort'), str)
                   and NAME.fullmatch(x['effort']) and x['effort'] not in NEVER]
        efforts = list(dict.fromkeys(efforts))
        if not efforts:
            continue
        seen.add(slug)
        d = m.get('default_reasoning_level')
        out.append((prio, slug, {'id': slug, 'name': _plain_display(m.get('display_name'), slug), 'efforts': efforts,
                                 'default_effort': d if d in efforts else efforts[0]}))
    return [x[2] for x in sorted(out, key=lambda r: (r[0], r[1]))]


def default_model(models, c):
    """"_codex".model when listed, else the first listed model; (id, said) where said is the plain note
    when the configured default is gone, else None."""
    ids = [m['id'] for m in models or []]
    if c['model'] in ids:
        return c['model'], None
    if not ids:
        return None, None
    return ids[0], (f"codex's default model {c['model']} is no longer in Codex's list; the first model Codex lists, "
                    f'{ids[0]}, is used instead')


def check(entry, cfg):
    """The health of the Codex command an entry runs (see the module text). In the choice form "model" is the default
    ("_codex".model, or the first listed model when it is gone) and "models" what the viewer may choose from."""
    out = {'ok': False, 'class': 'config', 'bin': None, 'expected_version': None, 'observed_version': None,
           'model': None, 'model_present': None, 'models': None, 'reason': None}
    try:
        c = settings(cfg)
    except ValueError as e:
        return dict(out, reason=str(e))
    out.update(bin=c['bin'], expected_version=c['version'], model=c['model'])
    b = c['bin']
    if not (os.path.isfile(b) and os.access(b, os.X_OK)):
        return dict(out, **{'class': 'missing', 'reason': f'codex rule: {b} not found or not executable'})
    env, t = _env(entry), c['probe_timeout_s']
    text, why = _probe([b, '--version'], env, t)
    lines = text.strip('\n').split('\n') if text is not None else []
    m = VERSION.fullmatch(lines[0].strip()) if len(lines) == 1 else None
    if m is None:
        return dict(out, **{'class': 'version unknown',
                            'reason': f'codex rule: the version of {b} is not known ({why or "unexpected --version output"})'})
    out['observed_version'] = m.group(1)
    text, why = _probe([b, 'debug', 'models'], env, t)
    choice = choice_form(entry.get('cmd') if isinstance(entry, dict) else None)
    if not choice:                     # the fixed form: _codex.model, which must be listed
        got = listed(text) if text is not None else None
        if got is None:
            return dict(out, **{'class': 'catalogue unknown',
                                'reason': f'codex rule: the model catalogue of {b} is not known '
                                          f'({why or "debug models did not print a catalogue"})'})
        out.update(model=c['model'], model_present=c['model'] in [x['id'] for x in got])
        return _versioned(out, c, b, None)
    models = listed(text) if text is not None else None
    if not models:
        return dict(out, **{'class': 'catalogue unknown',
                            'reason': f'codex rule: the model catalogue of {b} is not known '
                                      f'({why or "debug models did not print a catalogue"})'})
    out['models'] = models
    out['model'], gone = default_model(models, c)
    ids = [x['id'] for x in models]
    out['model_present'] = out['model'] in ids
    return _versioned(out, c, b, gone)


def _versioned(out, c, b, gone):
    """The end of check(): the model missing, then the version rule (only a copy with require_version refuses), then the default note."""
    if not out['model_present']:
        return dict(out, **{'class': 'model missing',
                            'reason': f'codex rule: model {out["model"]} is not in the catalogue of {b}'})
    pre = ' (a pre-release)' if '-' in out['observed_version'] else ''
    if out['observed_version'] != c['version'] and c.get('require_version') is True:     # a copy made for a live test only
        return dict(out, **{'class': 'version differs',
                            'reason': f'codex rule: {b} is version {out["observed_version"]}{pre}; this configuration '
                                      f'requires exactly {c["version"]}'})
    if out['observed_version'] != c['version']:
        return dict(out, ok=True, **{'class': 'version differs',
                                     'reason': f'codex warning: {b} is version {out["observed_version"]}{pre}, '
                                               f'expected {c["version"]}; model {out["model"]} is present'
                                               + (f'; {gone}' if gone else '')})
    if gone:
        return dict(out, ok=True, **{'class': 'default gone', 'reason': f'codex warning: {gone}'})
    return dict(out, ok=True, **{'class': 'ok'})


def preflight(name, entry, cfg):
    """None for a harness that is not Codex; otherwise check(), refused (ValueError) unless ok. Run before anything
    is written for a job."""
    if not is_codex(entry, cfg.get('_codex') if isinstance(cfg.get('_codex'), dict) else None):
        return None
    why = config_problem(cfg, name)
    if why:
        raise ValueError(why)
    r = check(entry, cfg)
    if not r['ok']:
        raise ValueError(r['reason'])
    return r
