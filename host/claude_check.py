#!/usr/bin/env python3
"""Claude Code health and the Claude card command's one allowed shape, for the doctor, Send and Mark.

"_claude": {"bin": "{claude}" (filled from this user's install record), "version": the Claude Code version the live
            escape test ran on, X.Y.Z, "probe_timeout_s": 1-120}
The escape test is a live run that tries to make the card agent read or reach something outside its job folder.
The Claude entry (role "claude", user_config) runs exactly one of FORMS: Claude Code's print mode with the prompt
right after -p, the seven tools named in both --tools and --allowedTools (so they are the only built-in tools and need
no prompt; no Bash), --restricted (file tools confined to the working directory, user, project and local settings
ignored), no permission prompts, no MCP server, no saved session, the JSON report on stdout, and the model and effort
the viewer chose (placeholders the host fills after checking them against the entry's own lists). Form "B" adds
--safe-mode (documented to switch off CLAUDE.md, skills, plugins, hooks, MCP servers, custom commands and agents).
Never --bare (it never reads the subscription login, so every card would need an API key), never a flag that widens
what runs or what can be written; config_problem() refuses any other command. This version ships the entry off: in its
escape test (form A, Claude Code 2.1.310) the page-reading tool reached this Mac's own network address (127.0.0.1).

check(entry, cfg) runs one probe: BIN --version (no model turn), with the entry's PATH and the allow-list environment
(bridge.harness_env), no stdin, at most PROBE_BYTES, the timeout; the first X.Y.Z of a one-line answer is the version.
Older than "_claude".version: refused (the escape test did not run on it); newer: a warning on the doctor line and the
card; the same: ok. Claude Code has no model-list command, so models are not checked before a card.
"""
import os
import re

import codex_check

TOOLS = 'Read,Write,Edit,Glob,Grep,WebSearch,WebFetch'          # the seven, no Bash
FORM_A = ['{claude}', '-p', '{prompt}', '--restricted', '--tools', TOOLS, '--allowedTools', TOOLS, '--strict-mcp-config',
          '--no-session-persistence', '--permission-prompts', 'none', '--output-format', 'json', '--model', '{model}',
          '--effort', '{effort}']
FORM_B = FORM_A[:4] + ['--safe-mode'] + FORM_A[4:]
FORMS = {'A': FORM_A, 'B': FORM_B}
SEMVER = re.compile(r'([0-9]+)\.([0-9]+)\.([0-9]+)')
ALIASES = ('fable', 'opus', 'sonnet')                            # Claude Code's aliases
EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max')              # --effort's levels in 2.1.310's help; never ultracode


def settings(cfg):
    """The "_claude" block, or ValueError naming what is wrong with it."""
    c = cfg.get('_claude')
    ok = (isinstance(c, dict) and set(c) <= {'bin', 'version', 'probe_timeout_s', 'why'}
          and isinstance(c.get('bin'), str) and os.path.isabs(c['bin'])
          and isinstance(c.get('version'), str) and SEMVER.fullmatch(c['version']) is not None
          and type(c.get('probe_timeout_s')) is int and 1 <= c['probe_timeout_s'] <= 120)
    if not ok:
        raise ValueError('claude rule: host/harnesses.json "_claude" must give bin (absolute), version (X.Y.Z) and '
                         'probe_timeout_s (1-120)')
    return c


def is_claude(entry):
    import user_config
    return isinstance(entry, dict) and entry.get(user_config.ROLE) == 'claude'


def form_of(cmd):
    """'A' or 'B' when the raw command (placeholders not filled) is one of the allowed forms, else None."""
    return next((k for k, f in FORMS.items() if cmd == f), None)


def config_problem(cfg, name, raw_entry):
    """None when entry `name` is not Claude Code, or runs one of FORMS (checked on the entry as written) with the
    lists and defaults the panel may choose from; else the rule."""
    entry = cfg.get(name)
    if not is_claude(entry):
        return None
    try:
        settings(cfg)
    except ValueError as e:
        return str(e)
    if not isinstance(raw_entry, dict) or form_of(raw_entry.get('cmd')) is None:
        return (f'claude rule: {name} must run exactly the command the escape test checked (claude_check.FORMS); '
                'nothing may be added or left out')
    models, efforts = raw_entry.get('models'), raw_entry.get('efforts')
    if not (isinstance(models, list) and models and all(m in ALIASES for m in models)
            and isinstance(efforts, list) and efforts and all(e in EFFORTS for e in efforts)
            and raw_entry.get('default_model') in models and raw_entry.get('default_effort') in efforts):
        return f'claude rule: {name} must list models from {", ".join(ALIASES)} and efforts from {", ".join(EFFORTS)}'
    return None


def _version_tuple(s):
    m = SEMVER.fullmatch(s)
    return tuple(int(x) for x in m.groups()) if m else None


def check(entry, cfg):
    """{"ok", "class": "ok" | "version newer" | "version older" | "config" | "missing" | "version unknown", "bin",
    "expected_version", "observed_version", "reason"}; ok only for ok and version newer (a warning)."""
    import bridge
    out = {'ok': False, 'class': 'config', 'bin': None, 'expected_version': None, 'observed_version': None,
           'reason': None}
    try:
        c = settings(cfg)
    except ValueError as e:
        return dict(out, reason=str(e))
    out.update(bin=c['bin'], expected_version=c['version'])
    b = c['bin']
    if not (os.path.isfile(b) and os.access(b, os.X_OK)):
        return dict(out, **{'class': 'missing', 'reason': f'claude rule: {b} not found or not executable'})
    text, why = codex_check._probe([b, '--version'], bridge.harness_env(entry), c['probe_timeout_s'])
    lines = text.strip('\n').split('\n') if text is not None else []
    m = SEMVER.search(lines[0]) if len(lines) == 1 else None
    if m is None:
        return dict(out, **{'class': 'version unknown',
                            'reason': f'claude rule: the version of {b} is not known ({why or "unexpected --version output"})'})
    seen = out['observed_version'] = m.group(0)
    if _version_tuple(seen) < _version_tuple(c['version']):
        return dict(out, **{'class': 'version older',
                            'reason': f'claude rule: {b} is Claude Code {seen}, older than {c["version"]}, the version '
                                      'the escape test ran on; update Claude Code'})
    if seen != c['version']:
        return dict(out, ok=True, **{'class': 'version newer',
                                     'reason': f'claude warning: {b} is Claude Code {seen}; the escape test ran on '
                                               f'{c["version"]}'})
    return dict(out, ok=True, **{'class': 'ok'})


def preflight(name, entry, cfg, raw_entry):
    """None for a harness that is not Claude Code; otherwise check(), refused (ValueError) unless ok."""
    if not is_claude(entry):
        return None
    why = config_problem(cfg, name, raw_entry)
    if why:
        raise ValueError(why)
    r = check(entry, cfg)
    if not r['ok']:
        raise ValueError(r['reason'])
    return r
