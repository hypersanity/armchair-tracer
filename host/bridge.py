#!/usr/bin/env python3
"""The bridge between the overlay and the user's agent: protocol handling, detached jobs and their status.

Messages (all JSON objects with a "type"); replies are JSON objects whose "type" is the outcome:
  {"type":"config"}             -> {"type":"config","harnesses":[offered...],"default":"codex","off":[{"name","reason"}],
                                    "propose":[offered harnesses that can propose a start],
                                    "propose_off":[{"name","reason"}] (only when an offered harness's proposal is off)}
  {"type":"resolve","video_id":V,"time":T,"back":N,"seq":Q}      -> {"type":"span", ...the span..., "refusal":null|"<rule>",
                                       "size":{..}|null, "seq":Q} (no folder, no launch; seq echoed if sent). `back`
                                       extends the selection's start by whole sentences; `last` is always the clicked word.
  {"type":"send","video_id":V,"first":I,"last":J,"mark_start_s":S,"cutoff_s":C,"harness":H}
                                                                 -> {"type":"accepted","job":ID}
  {"type":"mark","mark_id":"C1-05","harness":H}  (the oldest message form, for registered marks) -> {"type":"accepted","job":ID}
  {"type":"status","job":ID}  -> {"type":"running","elapsed_s":..} | {"type":"done",card,live,summary,..}
                                 | {"type":"failed","reason":..,..} | {"type":"cancelled",..} | {"type":"crashed",..}
  {"type":"propose","video_id":V,"time":T,"harness":H}           -> {"type":"proposing","token":TOKEN}
  {"type":"proposal","token":TOKEN} -> {"type":"proposal-running",..} | {"type":"proposal","back":N,"reason":..,..}
                                       | {"type":"proposal-failed","reason":..}
  {"type":"stop","job":ID}, {"type":"jobs"}, {"type":"settings","quota_warning":true}: below.
Every refusal is {"type":"error","error":"<rule>: ..."} and is decided before any folder is written.

How a card is made: the overlay (extension/) records the captions the watch page's player shows and, at Mark, freezes
the words heard by then into a snapshot that comes with each preview (resolve) and with Send. click.py works out the
selection from it, build_job.py writes the job folder (instructions, the passage, the transcript heard up to the mark,
a copy of the skill), and the detached worker (`bridge.py DIR`) runs the harness command: the user's own Codex, filled
from this user's install record (user_config.resolve; PATH is never searched). The agent writes a card; the host then
checks it itself (live_check.run: the card's shape, every quote against the transcript it was sent, every cited page
fetched again) and records start.json and final.json atomically. status reports final.json, sized to fit one native
message (a card too large is shortened, says what was left out and names its run folder).

Rules that hold throughout:
- Only harnesses marked "offered": true in host/harnesses.json are offered or run; the others stay configured, off,
  with their reason. A Codex harness is checked (codex_check.preflight: program, version, the exact model in the
  catalogue) before any job, token, request file or worker. Config with a "video_id" (a Mark) adds "choices": per
  offered harness the models and efforts the host allows (Codex: `codex debug models`; efforts that hand the work to
  other agents are never offered) and the viewer's remembered choice (settings.json); Send carries "model" and
  "effort", which the host checks against its own offer before anything is written and remembers at an accepted Send.
- Every card or proposal harness (role "codex" or "claude") gets an allow-list environment
  (user_config.harness_environ: HOME, USER, LOGNAME, LANG, TMPDIR, SHELL, LC_* and the entry's PATH), so no API key or
  token in Chrome's environment can reach it; launch.json records the names it was given, never the values.
- Every reply and every saved record is masked as a whole (URL user information) where it leaves the host, before it
  is shortened; final.json names the job folder the agent worked in as not checked for private data.
- Send names the snapshot_digest its preview returned; "exclude" lists greyed-out sentences by their first words; a
  viewer-set speaker names exactly that selection. Before launch the host keeps its own copy of what it sent (job.sent/)
  and the sha256 of the instructions; made_with in request.json and final.json records what made the card (product and
  version, extension version, harness and its version, model and effort, date and time, video and Mark time) and the
  card shows it as one provenance line. A record made before 0.8 has no product name and is said as podcast-mark-card.
- A proposal (where a marked point starts) sees only the words up to the mark, as data in its prompt, and runs under
  /usr/bin/sandbox-exec with a profile the host writes (reading file contents refused under /Users, /Volumes,
  /private/tmp, HOME and the repository, except its own folder and its entry's "read" folders, minus its "deny"
  paths); before each run the worker proves the profile refuses a file it has just put beside the job folder. Its event
  log is read after the run and any tool call fails it. That check is an audit after the fact, so the shipped proposal
  is off, with that reason; so is the caption clean-up (cleanup.py), which would run under the same rules.
- Stop: the handler and the worker each try to create the job's agent-end.json (only if absent, its content in place,
  os.link), so exactly one of "stopped" and "the agent exited" wins whatever the timing; the worker ends its own
  child's process group and records "cancelled". Once the agent has exited, Stop is refused and the host's checks are
  never interrupted. A stop for a job whose worker is gone ends the agent only when its recorded pid and start time
  (agent.json, compared in UTC) still match. "jobs" lists the last 20 cards from the host's own files; from two running
  agents on, Send first answers {"type":"quota-warning","running":N} unless the message carries "anyway": true.
- A Claude Code harness (role "claude", off in this version) is checked by claude_check, and its JSON report goes to
  agent-report.json beside the job folder, where the agent's file tools cannot write; the model that answered is read
  only from there.

Run as `bridge.py DIR` it is the detached worker for one job or proposal folder.
"""
import json
import hashlib
import math
import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import time
import uuid

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import build_job as bj  # noqa: E402
import click  # noqa: E402

DEFAULT_TIMEOUT_S = 1500
JOB_ID = re.compile(r'[A-Za-z0-9]{1,64}')
SYSTEM_PATH = ('/usr/bin', '/bin', '/usr/sbin', '/sbin')   # what a harness gets on PATH after its own folders
SEQ_MAX = 2**31 - 1
OFF = 'not shown to write only inside its job folder'         # reason for an entry without "offered": true
PROPOSE_TIMEOUT_S = 60
MAX_ANSWER_BYTES = 64 * 1024
SANDBOX = '/usr/bin/sandbox-exec'                           # the read boundary for proposals (macOS Seatbelt)
DENIED_READS = ('/Users', '/Volumes', '/private/tmp', '/tmp')   # plus HOME and the repository
SAFE_PATH = re.compile(r'/[A-Za-z0-9 ._@+,=~/-]*')           # paths that need no quoting in a sandbox profile
MAX_REPLY = 1024 * 1024                                     # native_host.MAX_OUT, Chrome's limit for one reply
EVENTS = 'codex-json'                                      # the event log format the host can audit for tool calls
MAX_EVENT_BYTES = 8 * 1024 * 1024                          # the proposal's event log (its stdout) read at most
EVENT_TYPES = ('thread.started', 'turn.started', 'turn.completed', 'turn.failed', 'item.started', 'item.updated',
               'item.completed', 'error')                  # codex exec --json event types (codex-cli 0.171.0)
NOT_TOOLS = ('agent_message', 'reasoning', 'error')        # the only item types that are not a tool call
TOKEN = re.compile(r'[0-9a-f]{12}')                         # the job tokens the host makes (uuid4 hex, 12)
AGENT = 'agent.json'                                       # the card agent's pid and start time, after launch
END = 'agent-end.json'                                     # who ended the agent's phase; created only if absent
STEP_S = 0.2                                               # how often the worker looks for a stop
LIST_MAX = 20                                              # the reopen list
WARN_FROM = 2                                              # the warning when this many agents run
STOPPED = 'stopped by the viewer before the card agent finished; no card was made'
CHECKING = 'the analysis is done; the card is being checked'
FINISHED = 'this card has already finished; nothing was stopped'
OVERLAY_VALUE = re.compile(r'[A-Za-z0-9._-]{1,32}')        # a version or a language tag as the overlay sends it
BUDGET = 'check budget ran out'                              # live_check's reason, exactly
SETUP = 'setup rule: host/harnesses.json is missing or not valid JSON; this folder is incomplete: get it again'
INSTALL_COMMAND = 'python3 host/install.py install'
REPORT = 'agent-report.json'                                # Claude Code's JSON report, outside job/
REPORT_MAX = 1024 * 1024
ANSWERED_SOURCE = "Claude Code's own report"
NOT_BY_CODEX = 'not reported by Codex'
PLAIN = re.compile(r'[A-Za-z0-9._-]{1,64}')                 # a model or an effort as the page may send it
NEVER_EFFORTS = ('ultra', 'ultracode')                      # never accepted: these efforts hand the work to other agents
PRODUCT = 'Armchair Tracer'                                 # the product's name, as made_with records it
NOTHING_RUNS = 'this card stopped without a result; nothing is running'
USAGE = 'modelUsage'                    # the report field that names the models (as a live run showed)
USAGE_MAX = 8                                               # models read from one report at most
MODEL_NAME = re.compile(r'[A-Za-z0-9._:@/\[\]-]{1,80}')      # a model name as the record keeps it


def runs():
    return ROOT / 'runs' / 'bridge'


def proposals():
    return ROOT / 'runs' / 'propose'


def harnesses():
    """Launchable harnesses: keys of host/harnesses.json not starting with '_' whose value has a string-list cmd and
    an optional path that lists absolute folders. Placeholders filled from this user's install record
    (user_config.resolve), the one resolver the doctor and codex_check use too."""
    import user_config
    cfg, _ = user_config.resolve(raw_harnesses())
    names = [k for k, v in cfg.items() if not k.startswith('_') and isinstance(v, dict)
             and isinstance(v.get('cmd'), list) and v['cmd'] and all(isinstance(c, str) for c in v['cmd'])
             and isinstance(v.get('path', []), list) and all(isinstance(f, str) and os.path.isabs(f) for f in v.get('path', []))]
    return cfg, names


def raw_harnesses():
    """host/harnesses.json as written (placeholders not filled), or ValueError in plain words (never an internal
    error)."""
    try:
        doc = json.loads((ROOT / 'host' / 'harnesses.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        raise ValueError(SETUP) from None
    if not isinstance(doc, dict):
        raise ValueError(SETUP)
    return doc


def command_problem(entry):
    """None if the harness command (cmd[0]) is an absolute path to an executable file; otherwise the launch error.
    PATH is never searched, so Chrome's environment cannot change which program runs."""
    cmd = entry['cmd'][0]
    if os.path.isabs(cmd) and os.path.isfile(cmd) and os.access(cmd, os.X_OK):
        return None
    return f'launch error: {cmd} not found or not executable'


def harness_env(entry):
    """This process's environment with PATH = the entry's own folders, then the system folders; nothing else.
    A Claude Code harness gets only an allow list (user_config.ENV_KEEP and LC_*) and that PATH: no
    ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN or any other credential variable can reach it (cards run on the viewer's
    own Claude login, never an API key). So does a Codex harness (role "codex", its proposal and
    clean-up commands included): no OPENAI_API_KEY, CODEX_API_KEY or other key reaches it, so a card runs on the
    ChatGPT login (~/.codex under HOME) and never bills the API. An entry without a role (a hand-made harness) keeps
    this process's environment."""
    import user_config
    folders = list(entry.get('path', []))
    path = os.pathsep.join(folders + [f for f in SYSTEM_PATH if f not in folders])
    if isinstance(entry, dict) and entry.get(user_config.ROLE) in ('claude', 'codex'):
        return user_config.harness_environ(path)
    return dict(os.environ, PATH=path)


def off_reason(entry):
    """None if the entry is offered ("offered": true); otherwise why it is off (fail closed)."""
    if entry.get('offered') is True:
        return None
    reason = entry.get('off_reason')
    return reason.strip() if isinstance(reason, str) and reason.strip() else OFF


def proposer(entry):
    """The entry's proposal command ({"cmd": [...], "read": [...], "deny": [...], "timeout_s": N}), or None if it has
    none."""
    p = entry.get('propose')
    ok = isinstance(p, dict) and isinstance(p.get('cmd'), list) and p['cmd'] and all(isinstance(c, str) for c in p['cmd'])
    return p if ok else None


def _home():
    return os.path.realpath(os.environ.get('HOME') or os.path.expanduser('~'))


def _inside(a, b):
    """True if path a is b or lies below it (both real paths)."""
    return a == b or a.startswith(b.rstrip('/') + '/')


def propose_problem(P):
    """None if the proposal can run inside its read boundary; otherwise why it is off. An "off_reason" turns it
    off by hand (for example after a failed live check). The "read" folders must be existing absolute folders that
    neither hold nor lie inside the repository and are not HOME or above it; "deny" entries are absolute paths (a *
    may stand for any characters within the last name)."""
    by_hand = P.get('off_reason')
    if isinstance(by_hand, str) and by_hand.strip():
        return by_hand.strip()
    if not (os.path.isfile(SANDBOX) and os.access(SANDBOX, os.X_OK)):
        return f'no read boundary: {SANDBOX} is not available'
    root, home = os.path.realpath(ROOT), _home()
    read, deny = P.get('read', []), P.get('deny', [])
    if not (isinstance(read, list) and isinstance(deny, list) and all(isinstance(x, str) for x in read + deny)):
        return 'no read boundary: "read" and "deny" must be lists of paths'
    for f in read:
        r = os.path.realpath(f) if os.path.isabs(f) else ''
        if not (r and os.path.isdir(r) and SAFE_PATH.fullmatch(r)) or _inside(root, r) or _inside(r, root) or _inside(home, r):
            return f'no read boundary: "read" folder {f!r} is not allowed'
    for f in deny:
        if not (os.path.isabs(f) and SAFE_PATH.fullmatch(f.replace('*', '')) and '*' not in os.path.dirname(f)):
            return f'no read boundary: "deny" path {f!r} is not allowed'
    if P.get('events') != EVENTS:                     # a proposal whose tool use cannot be read does not run
        return f'no tool check: "events" must be "{EVENTS}" (the event log the host reads for tool calls)'
    return None


def tool_calls(raw):
    """(the item types in a `codex exec --json` event log that are tool calls, None) or ([], why the log cannot
    show that no tool was called). Every line must be a JSON event of a known type; any item other than the model's
    message, its reasoning or an error notice is a tool call (an unknown item type counts as one); the log must hold a
    finished turn and a message."""
    if raw is None:
        return [], 'the event log is missing or larger than 8 MiB'
    calls, done, said = [], False, False
    for line in raw.decode('utf-8', 'replace').splitlines():
        if not line.strip():
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            return [], 'a line of the event log is not JSON'
        t = ev.get('type') if isinstance(ev, dict) else None
        if t not in EVENT_TYPES:
            return [], f'unknown event type {_mask(str(t))[:40]!r}'            # masked before it is cut
        done = done or t == 'turn.completed'
        item = ev.get('item')
        if t.startswith('item.'):
            kind = item.get('type') if isinstance(item, dict) else None
            if kind not in NOT_TOOLS:
                calls.append(_mask(str(kind))[:40])
            said = said or kind == 'agent_message'
    if not (done and said):
        return [], 'the event log shows no finished turn with a message'
    return list(dict.fromkeys(calls)), None


def _mask(text):
    from live_check import mask
    return mask(text)


def _masked(obj):
    """A reply or record with mask() applied to every string in it (live_check.masked)."""
    from live_check import masked
    return masked(obj)


def _rule(f):
    """A Seatbelt filter for a path: subpath, or a regex when the last name holds *."""
    if '*' not in f:
        return f'(subpath "{os.path.realpath(f)}")'
    head, name = os.path.split(f)
    pat = ''.join('[^/]*' if ch == '*' else ('\\' + ch if ch in '.^$|?+()[]{}\\' else ch) for ch in name)
    esc = ''.join('\\' + ch if ch in '.^$|?+()[]{}\\' else ch for ch in os.path.realpath(head))
    return f'(regex #"^{esc}/{pat}(/|$)")'


def sandbox_profile(P, job):
    """The Seatbelt profile for one proposal: reading file contents is refused under /Users, /Volumes,
    /private/tmp, HOME and the repository; allowed again in the entry's "read" folders; refused in its "deny" paths;
    allowed in the proposal's own job folder (last rule wins). Everything else is the system's default."""
    denied = ' '.join(f'(subpath "{d}")' for d in dict.fromkeys(DENIED_READS + (_home(), os.path.realpath(ROOT))))
    lines = ['(version 1)', '(allow default)', f'(deny file-read-data {denied})']
    if P.get('read'):
        lines.append('(allow file-read-data ' + ' '.join(_rule(f) for f in P['read']) + ')')
    if P.get('deny'):
        lines.append('(deny file-read-data ' + ' '.join(_rule(f) for f in P['deny']) + ')')
    lines.append(f'(allow file-read-data (subpath "{os.path.realpath(job)}"))')
    return '\n'.join(lines) + '\n'


def _fill(c, values):
    """{prompt}, {job}, {model} and {effort} replaced in one pass, so text put in for one is never read as
    another."""
    return re.sub(r'\{(prompt|job|model|effort)\}', lambda m: values.get(m.group(1), m.group(0)), c)


def command_for(H, prompt, job, model=None, effort=None):
    """The harness command for one job, every element filled in one pass (every caller builds it here). model and
    effort are the host's own record of the choice."""
    values = {'prompt': prompt, 'job': str(job)}
    if model is not None:
        values['model'] = model
    if effort is not None:
        values['effort'] = effort
    return [_fill(c, values) for c in H['cmd']]


def harness(name):
    """The entry for an offered harness; an unknown or off one is refused before anything is written."""
    cfg, names = harnesses()
    if not isinstance(name, str) or name not in names:
        raise ValueError(f'unknown harness {name!r}')
    why = off_reason(cfg[name])
    if why:
        raise ValueError(f'harness rule: {name} is off: {why}')
    return cfg[name]


def _atomic(path, obj):
    tmp = path.with_name(f'.{path.name}.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(obj, indent=1), encoding='utf-8')     # ASCII escapes: any text can be recorded
    os.replace(tmp, path)


def _read(path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def _proc_start(pid, utc=True):
    """The start time the system reports for a process (ps lstart), or None if there is no such process. In
    UTC (TZ=UTC), so a change of this Mac's time zone never makes a live process look gone; records say so
    with "tz": "UTC"."""
    env = {'LC_ALL': 'C', 'PATH': '/usr/bin:/bin', **({'TZ': 'UTC'} if utc else {})}
    try:
        p = subprocess.run(['/bin/ps', '-o', 'lstart=', '-p', str(pid)], capture_output=True, text=True, timeout=10,
                           env=env)
    except (OSError, subprocess.SubprocessError):
        return None
    s = p.stdout.strip()
    return s if p.returncode == 0 and s else None


def _stamp(pid):
    """The record of a process: pid, start time in UTC and the zone that time is in."""
    return {'pid': pid, 'started': time.time(), 'proc_start': _proc_start(pid), 'tz': 'UTC'}


def _alive_rec(rec):
    return isinstance(rec, dict) and _alive(rec.get('pid'), rec.get('proc_start'), rec.get('tz'))


def _alive(pid, proc_start, tz=None):
    """True only while the recorded process still runs: its PID exists and has the start time recorded for it, so
    a reused PID never makes a dead worker look alive. A record with "tz": "UTC" is compared in UTC;
    one without (written before v0.7e, in local time) matches either form."""
    if type(pid) is not int or pid <= 0 or not isinstance(proc_start, str) or not proc_start:
        return False
    try:
        os.waitpid(pid, os.WNOHANG)   # reap our own finished child, if it is one
    except ChildProcessError:
        pass
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    if _proc_start(pid) == proc_start:
        return True
    return tz != 'UTC' and _proc_start(pid, utc=False) == proc_start


def _kill_group(pgid):
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def _failed(d, reason, request=None):
    _final(d, {'outcome': 'failed', 'reason': reason, 'seconds': 0}, request)     # made_with too


def _final(d, final, request):
    """The one writer of every final record: made_with from the request the caller already holds (read
    once, before any run), the folder named under not_checked_for_private_data, masked as a whole and
    written atomically."""
    made = request.get('made_with') if isinstance(request, dict) else None
    if isinstance(made, dict) and not isinstance(final.get('made_with'), dict):    # the worker's, with the answer
        final['made_with'] = made
    final['not_checked_for_private_data'] = _unvouched(d)
    _atomic(d / 'final.json', _masked(final))


def _unvouched(d):
    """The folder named under not_checked_for_private_data in every final record (live_check.not_vouched)."""
    from live_check import not_vouched
    return not_vouched(d / 'job')


def _preflight(name, entry):
    """The Codex health of a harness about to get a job (codex_check.preflight), or ValueError (refused before
    anything is written). Its "models" are what chosen() checks the viewer's choice against; for
    Claude Code, claude_check.preflight (the command checked against the escape test's forms)."""
    import codex_check
    import claude_check
    cfg, _ = harnesses()
    if claude_check.is_claude(entry):
        return claude_check.preflight(name, entry, cfg, raw_harnesses().get(name))
    return codex_check.preflight(name, entry, cfg)


def _role(entry):
    import user_config
    return entry.get(user_config.ROLE) if isinstance(entry, dict) else None


def offer(name, entry, health):
    """What the host allows for this harness: ([{id, name, efforts, default_effort}], default model) or
    ([], None) for a harness without a model choice. Codex: health['models'] (the catalogue the preflight or the Mark
    read); Claude Code: the entry's own lists."""
    if _role(entry) == 'claude':
        raw = raw_harnesses().get(name) or {}
        efforts = [e for e in raw.get('efforts') or [] if e not in NEVER_EFFORTS]
        models = [{'id': m, 'name': m, 'efforts': efforts, 'default_effort': raw.get('default_effort')}
                  for m in raw.get('models') or []]
        return models, raw.get('default_model')
    if isinstance(health, dict) and isinstance(health.get('models'), list):
        import codex_check
        cfg, _ = harnesses()
        return health['models'], codex_check.default_model(health['models'], codex_check.settings(cfg))[0]
    return [], None


def chosen(name, entry, health, model, effort):
    """The (model, effort) a Send runs: the message's pair checked against what the host itself offers
    (never trusted from the page), or the defaults when the message carries neither (a panel older than 0.7e).
    ValueError before anything is written."""
    models, default = offer(name, entry, health)
    if not models:
        return None, None
    bj.require((model is None) == (effort is None), 'choice rule: a Send carries both model and effort, or neither')
    if model is None:
        m = next(x for x in models if x['id'] == default)
        return m['id'], m['default_effort']
    ids = [x['id'] for x in models]
    bj.require(isinstance(model, str) and PLAIN.fullmatch(model) is not None and model in ids,
               f'choice rule: {name} does not offer the model {str(model)[:64]!r} (offered: {", ".join(ids)})')
    m = next(x for x in models if x['id'] == model)
    bj.require(isinstance(effort, str) and PLAIN.fullmatch(effort) is not None and effort not in NEVER_EFFORTS
               and effort in m['efforts'],
               f'choice rule: {name} model {model} does not offer the effort {str(effort)[:64]!r} (offered: '
               f'{", ".join(m["efforts"])})')
    return model, effort


def remembered(name, models, default):
    """(model, effort, note, keep) for this harness from settings.json: the viewer's last choice when
    still offered, else the default with a note said once (keep False: the stale value is to be dropped)."""
    import user_config
    got = user_config.read_settings()['choice'].get(name)
    d = next((x for x in models if x['id'] == default), models[0])
    if not isinstance(got, dict):
        return d['id'], d['default_effort'], None, True
    m = next((x for x in models if x['id'] == got['model']), None)
    if m is None:
        return (d['id'], d['default_effort'], f"Your last model for {name}, {got['model']}, is no longer offered; "
                f"{d['id']} is used.", False)
    if got['effort'] not in m['efforts']:
        return (m['id'], m['default_effort'], f"Your last effort for {name} {m['id']}, {got['effort']}, is no longer "
                f"offered; {m['default_effort']} is used.", False)
    return m['id'], got['effort'], None, True


def choices(cfg, offered):
    """Per offered harness {models, default, chosen, note, error}, and the harness to preselect
    (the remembered one when still offered). Codex's models are read with one catalogue probe (never a model turn);
    when it cannot be read the harness has no models and the reason with its next step. A remembered value that is no
    longer offered is dropped from settings.json here (a Mark only), so the panel says so once."""
    import codex_check
    import user_config
    out, drop = {}, []
    for n in offered:
        e = cfg[n]
        health, err = None, None
        if (codex_check.is_codex(e, cfg.get('_codex') if isinstance(cfg.get('_codex'), dict) else None)
                and codex_check.choice_form(e.get('cmd'))):        # the fixed form offers no choice
            try:
                c = codex_check.settings(cfg)
                text, why = codex_check._probe([c['bin'], 'debug', 'models'], codex_check._env(e), c['probe_timeout_s'])
                models = codex_check.listed(text) if text is not None else None
                health = {'models': models} if models else None
                if not models:
                    err = (f"codex rule: the model catalogue of {c['bin']} is not known "
                           f'({why or "debug models did not print a catalogue"}); log Codex in with ChatGPT in Terminal '
                           '(codex login), then Mark again')
            except ValueError as x:
                err = str(x)
        models, default = offer(n, e, health)
        if not models:
            out[n] = {'models': [], 'error': err} if err else {'models': []}
            continue
        model, effort, note, keep = remembered(n, models, default)
        gone = codex_check.default_model(models, codex_check.settings(cfg))[1] if _role(e) != 'claude' and health else None
        out[n] = {'models': models, 'default': {'model': default, 'effort': next(x for x in models if x['id'] == default)
                                                ['default_effort']},
                  'chosen': {'model': model, 'effort': effort}, 'note': note or (gone and gone[0].upper() + gone[1:] + '.')}
        if not keep:
            drop.append(n)
    cur = user_config.read_settings()['choice']
    if drop:
        user_config.write_settings({'choice': {k: v for k, v in cur.items() if k not in drop}})
    h = cur.get('harness')
    return out, (h if h in offered else None)


def _warned(reply, health):
    """A job accepted with a Codex version that differs from the one expected carries the warning. So
    does one accepted with a Claude Code newer than the version its escape test ran on."""
    if health and health.get('class') in ('version differs', 'version newer') and reply.get('type') == 'accepted':
        return dict(reply, warning=health['reason'])
    return reply


def _now():
    """The time a job is made, with this Mac's UTC offset (tests replace it)."""
    import datetime
    return datetime.datetime.now().astimezone()


def product_version():
    """This folder's own version, as Chrome shows it (extension/manifest.json version_name), or None."""
    try:
        v = json.loads((ROOT / 'extension' / 'manifest.json').read_text(encoding='utf-8')).get('version_name')
    except (OSError, ValueError):
        return None
    return v if isinstance(v, str) and v else None


def made_with(h, health, video, mark_s, overlay=None, model=None, effort=None, role=None):
    """What makes this card, from the host's own knowledge only (never the agent's card): the product version,
    the harness, the Codex version the preflight saw and the model the command asks for (None for a harness that is
    not Codex), the date and time, the video and the Mark time (seconds). The extension's version and
    YouTube's interface language as the overlay sent them (None without an overlay: the mark message and other jobs
    made outside it), and the harness entry's settings (entry_settings). harness_version (the version the
    preflight saw, for Codex and Claude Code; codex_version stays for Codex), the model and effort asked for (the
    host's checked record of the choice), model_answered (filled by the worker after the run from Claude Code's own
    report; None until then and for Codex) with model_answered_source, and instructions_sha256 (filled before the
    launch, like sent_sha256). A Claude card's record also holds escape_test_version (the Claude
    Code version the escape test ran on, "_claude".version), model_helpers and model_output_tokens (filled by the
    worker from the report, like model_answered); a Codex card's record is unchanged."""
    hc = health if isinstance(health, dict) else {}
    ov = overlay if isinstance(overlay, dict) else {}
    out = {'name': PRODUCT, 'product': product_version(), 'harness': h,           # the product's name
           'codex_version': hc.get('observed_version') if role != 'claude' else None,
           'harness_version': hc.get('observed_version'),
           'model': model if model is not None else (hc.get('model') if role != 'claude' else None), 'effort': effort,
           'model_answered': None,
           'model_answered_source': {'codex': NOT_BY_CODEX, 'claude': 'not reported'}.get(role),
           'at': _now().isoformat(timespec='seconds'), 'video_id': video, 'mark_s': mark_s,
           'extension': ov.get('version'), 'interface': {'at_mark': ov.get('ui_at_mark'), 'at_notice': ov.get('ui_at_notice')}
           if overlay is not None else None, 'settings': entry_settings(h, effort), 'sent_sha256': None,
           'instructions_sha256': None}
    if role == 'claude':
        out.update(escape_test_version=hc.get('expected_version'), model_helpers=None, model_output_tokens=None)
    return out


def entry_settings(h, effort=None):
    """The harness entry's settings as written in host/harnesses.json, before the placeholders are filled (so the
    same on every Mac, and no private path): the reasoning effort its command asks for (a -c model_reasoning_effort
    pair, else None) and the sha256 of the canonical JSON of the entry together with the "_codex" block.
    the effort is chosen per card, so reasoning_effort is the effort asked for when there is one (the entry's command
    holds the placeholder); a Claude entry is hashed with its "_claude" block."""
    try:
        raw = raw_harnesses()
    except ValueError:
        return None
    entry = raw.get(h) if isinstance(raw.get(h), dict) else None
    if entry is None:
        return None
    for c in entry.get('cmd') or [] if effort is None else []:
        m = re.fullmatch(r'model_reasoning_effort="?([A-Za-z0-9_-]{1,20})"?', c) if isinstance(c, str) else None
        if m:
            effort = m.group(1)
    block = '_claude' if (entry.get('cmd') or [None])[0] == '{claude}' else '_codex'
    canon = json.dumps({'entry': entry, block: raw.get(block)}, sort_keys=True, separators=(',', ':'),
                       ensure_ascii=True)
    return {'reasoning_effort': effort, 'entry_sha256': hashlib.sha256(canon.encode('ascii')).hexdigest()}


def overlay_record(v):
    """The overlay's own record sent with Send ({version, ui_at_mark, ui_at_notice}), checked strictly: exactly
    those keys, each null or a short plain value (letters, digits, '.', '_', '-'). Absent: None. Anything else is
    refused before anything is written. It is what the page stated, an audit trail, not a proof."""
    if v is None:
        return None
    ok = (isinstance(v, dict) and set(v) == {'version', 'ui_at_mark', 'ui_at_notice'}
          and all(x is None or (isinstance(x, str) and OVERLAY_VALUE.fullmatch(x)) for x in v.values()))
    if not ok:
        raise ValueError('overlay rule: the extension\'s record (version, interface language) is not valid; reload the '
                         'extension and the tab')
    return dict(v)


def sent_sha256(d):
    """One sha256 over job.sent/ (what was given to the agent): for each regular file, sorted by its path
    inside the folder, the line `<path>\\0<sha256 of its bytes>\\n`; None without the folder."""
    root = d / 'job.sent'
    if not root.is_dir() or root.is_symlink():
        return None
    h = hashlib.sha256()
    for f in sorted(p for p in root.rglob('*') if p.is_file() and not p.is_symlink()):
        h.update(f'{f.relative_to(root).as_posix()}\0{hashlib.sha256(f.read_bytes()).hexdigest()}\n'.encode('utf-8'))
    return h.hexdigest()


def instructions_sha256(d):
    """One sha256 over the instructions the agent was given, JOB.md and the job's skill/ folder,
    in the form of sent_sha256 (sorted lines `<path inside job>\\0<sha256>\\n`); None without JOB.md."""
    job = d / 'job'
    if not (job / 'JOB.md').is_file():
        return None
    files = [job / 'JOB.md'] + sorted(p for p in (job / 'skill').rglob('*') if p.is_file() and not p.is_symlink()
                                      and '__pycache__' not in p.parts) if (job / 'skill').is_dir() else [job / 'JOB.md']
    h = hashlib.sha256()
    for f in sorted(files, key=lambda p: p.relative_to(job).as_posix()):
        h.update(f'{f.relative_to(job).as_posix()}\0{hashlib.sha256(f.read_bytes()).hexdigest()}\n'.encode('utf-8'))
    return h.hexdigest()


def version_warning(m):
    """One card line when the extension that recorded the captions is not this host's version, else None.
    A Send whose overlay record states no version warns too (the mark message and other jobs made outside the
    overlay send no overlay record: interface is None there, and they stay silent)."""
    if isinstance(m, dict) and isinstance(m.get('interface'), dict) and not m.get('extension'):
        return ('Warning: the extension that sent this card did not state its version. Reload the extension on '
                'chrome://extensions, then reload this tab.')
    if not isinstance(m, dict) or not isinstance(m.get('extension'), str) or not m.get('extension'):
        return None
    own = m.get('product') if isinstance(m.get('product'), str) and m.get('product') else '(version not known)'
    if m['extension'] == own:
        return None
    return (f"Warning: the captions were recorded by extension {m['extension']}; the host is {own}. Reload the "
            'extension on chrome://extensions, then reload this tab.')


def harness_warning(m):
    """One card line when Claude Code made the card in a version other than the one its escape
    test ran on (an older one is refused before the card, so this is a newer one), from the host's record; else None."""
    seen = m.get('harness_version') if isinstance(m, dict) else None
    tested = m.get('escape_test_version') if isinstance(m, dict) else None
    if not (isinstance(seen, str) and seen and isinstance(tested, str) and tested) or seen == tested:
        return None
    return (f'Warning: Claude Code {_mask(seen)[:40]} made this card; the escape test ran on Claude Code '
            f'{_mask(tested)[:40]}, so this version was not tested.')


def _names(v):
    """A recorded list of model names (at most USAGE_MAX), masked and shortened, or []."""
    ok = isinstance(v, list) and all(isinstance(x, str) and x for x in v)
    return [_mask(x)[:80] for x in v[:USAGE_MAX]] if ok else []


def answered_text(m):
    """What the card says after 'model that answered: ' for a record that names the models, else
    None: the main model with its source; on a tie (more than one main model in a record that keeps output tokens)
    each, saying it cannot tell which; then any helpers. A v0.7e record (every model in model_answered, no token
    counts) is said as it was recorded."""
    if not isinstance(m, dict):
        return None
    main, helpers = _names(m.get('model_answered')), _names(m.get('model_helpers'))
    if not main:
        return None
    src = m.get('model_answered_source')
    src = src if isinstance(src, str) and src else ANSWERED_SOURCE
    tie = len(main) > 1 and isinstance(m.get('model_output_tokens'), dict)
    said = ('cannot tell which of ' + ' and '.join(main) + ' (equal output tokens; ' + src if tie
            else ', '.join(main) + ' (' + src)
    tail = ('; helper' + ('s' if len(helpers) > 1 else '') + ': ' + ', '.join(helpers)) if helpers else ''
    return said + tail + ')'


def made_line(m):
    """The card's one provenance line, a rule over the record: a part is left out when it is not known, and the
    model is the one asked for (the host cannot see which model answered)."""
    import datetime
    if not isinstance(m, dict):
        return 'Made with: not recorded (cards made before version 0.7c do not record it).'
    s = lambda k: m.get(k) if isinstance(m.get(k), str) and m.get(k) else None
    parts = [f"{s('name') or 'podcast-mark-card'} {s('product') or '(version not known)'}",
             f"harness {s('harness') or '(not known)'}"]
    if s('codex_version'):
        parts.append(f"Codex {s('codex_version')}")
    elif s('harness_version'):                        # Claude Code's version
        parts.append(f"Claude Code {s('harness_version')}")
    if s('model'):
        parts.append(f"model {s('model')} (as requested)")
    if s('effort'):
        parts.append(f"effort {s('effort')} (as requested)")
    answered = answered_text(m)                       # only what the harness itself reported
    if answered:
        parts.append(f'model that answered: {answered}')
    elif s('model_answered_source'):
        parts.append(f"model that answered: {s('model_answered_source')}")
    try:
        t = datetime.datetime.fromisoformat(s('at') or '')
        z = t.strftime('%z')
        parts.append(f"on {t:%Y-%m-%d} at {t:%H:%M}" + (f' (UTC{z[:3]}:{z[3:]})' if z else ''))
    except ValueError:
        pass
    tail = []
    if s('video_id'):
        tail.append(f"video {s('video_id')}")
    if type(m.get('mark_s')) in (int, float) and bj.number(m['mark_s']) and m['mark_s'] >= 0:
        tail.append(f"Mark at {bj.clock(m['mark_s'])}")
    return 'Made with ' + ', '.join(parts) + ('; ' + ', '.join(tail) if tail else '') + '.'


def _new_job(request, entry, build, launch):
    """Admit a request that passed every check: token and request record first, then the job folder, then the
    worker. From here on every failure is a failed job with its reason; a missing command is found before any
    job folder is built."""
    job = uuid.uuid4().hex[:12]
    d = runs() / job
    d.mkdir(parents=True)
    request = dict(request, requested=time.time())
    _atomic(d / 'request.json', request)
    reply = {'type': 'accepted', 'job': job}
    problem = command_problem(entry)
    if problem:
        _final(d, {'outcome': 'failed', 'reason': problem, 'seconds': 0, 'command': entry['cmd'][0],
                   'PATH': harness_env(entry)['PATH']}, request)
        return reply
    try:
        build(d / 'job')
        import live_check                        # the host's own copy of what it sends, before any launch
        live_check.record_sent(d / 'job')
    except Exception as e:
        shutil.rmtree(d / 'job', ignore_errors=True)
        shutil.rmtree(d / 'job.sent', ignore_errors=True)
        _failed(d, f'build error: {type(e).__name__}: {e}', request)
        return reply
    if isinstance(request.get('made_with'), dict):  # what was given to the agent, before any launch
        request['made_with'] = dict(request['made_with'], sent_sha256=sent_sha256(d),
                                    instructions_sha256=instructions_sha256(d))      # the instructions given
        _atomic(d / 'request.json', request)
    if launch:
        _spawn(d, request)
    return reply


def _spawn(d, request=None):
    try:
        with open(d / 'worker.log', 'w') as log:
            p = subprocess.Popen([sys.executable, str(HERE / 'bridge.py'), str(d)], stdout=log, stderr=log,
                                 stdin=subprocess.DEVNULL, start_new_session=True, cwd=str(d))
        _atomic(d / 'spawn.json', _stamp(p.pid))
    except OSError as e:
        _failed(d, f'launch error: {e}', request)


def _new_proposal(request, P, txt, launch):
    """Admit a proposal: the as-heard prefix goes into the prompt (kept, with the prompt, beside the job
    folder, outside what the proposal may read); the job folder holds only the answer schema, _harness/ and tmp/."""
    token = uuid.uuid4().hex[:12]
    d = proposals() / token
    job = d / 'job'
    (job / '_harness').mkdir(parents=True)
    (job / 'tmp').mkdir()
    _atomic(d / 'request.json', dict(request, requested=time.time()))
    (d / 'prefix.txt').write_bytes(txt.encode('utf-8'))
    template = (HERE / 'propose.md').read_text(encoding='utf-8')
    (d / 'prompt.txt').write_text(template.replace('{transcript}', txt, 1), encoding='utf-8')
    shutil.copyfile(HERE / 'propose.schema.json', job / 'schema.json')
    problem = command_problem(P)
    if problem:
        _failed(d, problem)
    elif launch:
        _spawn(d)
    return {'type': 'proposing', 'token': token}


def handle(msg, launch=True):
    """One message, one reply; the reply is masked as a whole where it leaves the host, so no error or refusal
    (which may quote what was sent, e.g. an invalid video id) carries a URL's user information."""
    return _masked(_handle(msg, launch))


def _handle(msg, launch):
    if not isinstance(msg, dict):
        return {'type': 'error', 'error': 'message rule: a message must be a JSON object'}
    t = msg.get('type')
    try:
        if t == 'mark':                       # the oldest message (registered marks): same refusals, same order
            h, mid = msg.get('harness'), msg.get('mark_id', '')
            entry = harness(h)
            marks = json.loads((ROOT / 'data' / 'marks-step1.json').read_text())
            if not isinstance(mid, str) or mid not in marks:
                return {'type': 'error', 'error': f'unknown mark {mid!r}'}
            mark = bj.load_mark(mid)
            bj.verified_prefix(mark, bj.turns_path(mark))
            health = _preflight(h, entry)         # before any job, token, request file or worker
            model, effort = chosen(h, entry, health, None, None)            # the defaults
            made = made_with(h, health, mark['clip'], mark['cutoff_s'], None, model, effort, _role(entry))
            return _warned(_new_job(dict({'harness': h, 'mark': mid, 'made_with': made},
                                         **({'model': model, 'effort': effort} if model else {})), entry,
                                    lambda job: bj.build_job(mark, bj.turns_path(mark), job), launch), health)
        if t == 'config':
            cfg, names = harnesses()
            default = cfg.get('_default')
            offered = [n for n in names if not off_reason(cfg[n])]
            why = {n: propose_problem(proposer(cfg[n])) for n in offered if proposer(cfg[n])}
            off = [{'name': n, 'reason': why[n]} for n in why if why[n]]
            reply = dict({'type': 'config', 'harnesses': offered, 'default': default if default in offered else None,
                          'off': [dict({'name': n, 'reason': off_reason(cfg[n])},
                                       **({'kind': 'not switched on'} if _switched_off(cfg[n]) else {}))
                                  for n in names if n not in offered and not _unset(cfg[n], 'claude')],
                          'propose': [n for n in why if not why[n]]}, **({'propose_off': off} if off else {}))
            if any(_unset(cfg[n]) for n in names if n not in offered) and not any(   # where to run the one command
                    _role(cfg[n]) in ('codex', 'claude') and not _unset(cfg[n], _role(cfg[n])) for n in names):
                reply['install'] = {'folder': str(ROOT), 'command': INSTALL_COMMAND}
            if 'video_id' in msg:             # which source Mark uses; nothing else is read
                v = msg['video_id']
                bj.require(isinstance(v, str) and bj.CLIP.fullmatch(v) is not None, f'video rule: invalid video id {v!r}')
                reply['source'] = 'prepared' if (ROOT / 'data' / f'{v}.turns-v2.json').is_file() else 'captions'
                reply['choices'], last = choices(cfg, offered)              # a Mark only
                if last:                                                    # the remembered harness
                    reply['default'] = last
            return reply
        if t == 'resolve':
            return _resolve(msg)
        if t == 'send':
            src = click.source(msg.get('video_id'), msg.get('captions'))
            cap = src.get('captions')
            if cap:                           # the preview's snapshot, and no other
                bj.require(msg.get('snapshot_digest') == cap['digest'],
                           'snapshot rule: the captions sent are not the ones this preview was made from; Mark again')
            span = click.check_span(src, msg.get('first'), msg.get('last'), msg.get('mark_start_s'),
                                    msg.get('cutoff_s'), msg.get('exclude'))
            click.span_prefix(src, span)
            if cap:
                import captions
                speaker = captions.speaker(msg.get('speaker'), span)          # this selection only
            else:
                bj.require(msg.get('speaker') is None, 'speaker rule: a speaker is set only for captions')
            h = msg.get('harness')
            entry = harness(h)
            overlay = overlay_record(msg.get('overlay'))                         # refused before anything
            anyway, never = msg.get('anyway', False), msg.get('never_again', False)
            bj.require(type(anyway) is bool and type(never) is bool, 'send rule: anyway and never_again are true or false')
            asked, effort = msg.get('model'), msg.get('effort')
            bj.require(asked is None or (isinstance(asked, str) and PLAIN.fullmatch(asked) is not None),
                       f'choice rule: {h} does not offer the model {str(asked)[:64]!r}')   # before any probe
            health = _preflight(h, entry)         # before any job, token, request file or worker
            model, effort = chosen(h, entry, health, asked, effort)             # what the host offers
            warn = quota_warning(anyway)                                         # before anything is written
            if warn:
                return warn
            request = {'harness': h, 'video_id': src['clip'], 'first': span['first'], 'last': span['last'],
                       **({'model': model, 'effort': effort} if model else {}),
                       'mark_start_s': span['mark_start_s'], 'cutoff_s': span['cutoff_s'],
                       **({'exclude': span['exclude']} if span['exclude'] else {}),     # the host's record
                       **({'snapshot_digest': cap['digest'], 'snapshot_id': cap['id']} if cap else {}),
                       'made_with': made_with(h, health, src['clip'],
                                              cap['mark_ms'] / 1000 if cap else span['cutoff_s'], overlay, model, effort,
                                              _role(entry))}
            import user_config
            if anyway and never:                  # "Don't show this again", only with "Send anyway"
                user_config.write_settings({'quota_warning': False})
            if asked is not None:                 # remembered at an accepted Send, never on a click
                cur = user_config.read_settings()['choice']
                user_config.write_settings({'choice': dict(cur, harness=h, **{h: {'model': model, 'effort': effort}})})
            if not cap:
                return _warned(_new_job(request, entry, lambda job: click.build_span_job(src, span, job), launch),
                               health)
            import cleanup
            plan = cleanup.state_for(entry, propose_problem)                    # off while it has an off_reason
            return _warned(_new_job(request, entry, lambda job: click.build_span_job(src, span, job, speaker, plan),
                                    launch), health)
        if t == 'status':
            return status(msg.get('job'))
        if t == 'stop':                       # the viewer's Stop on a running card
            return stop(msg.get('job'))
        if t == 'jobs':                       # the reopen list
            return jobs()
        if t == 'settings':                   # turn the third-card warning back on
            import user_config
            if msg.get('quota_warning') is not True or set(msg) != {'type', 'quota_warning'}:
                raise ValueError('settings rule: only {"quota_warning": true} (turn the warning back on) is accepted')
            user_config.write_settings({'quota_warning': True})
            return {'type': 'settings', 'quota_warning': True}
        if t == 'propose':                    # a start proposal for the clicked sentence, never a card job
            h = msg.get('harness')
            P = proposer(harness(h))
            if P is None:
                raise ValueError(f'proposal rule: {h} cannot propose a start')
            why = propose_problem(P)
            if why:
                raise ValueError(f'proposal rule: {h} cannot propose a start: {why}')
            src = click.source(msg.get('video_id'))           # proposals are for prepared exports only
            span = click.resolve(src, msg.get('time'))
            txt, _ = click.span_prefix(src, span)
            request = {'purpose': 'propose', 'harness': h, 'video_id': src['clip'], 'time': msg.get('time'),
                       'first': span['first'], 'last': span['last']}
            return _new_proposal(request, P, txt, launch)
        if t == 'proposal':
            return proposal(msg.get('token'))
    except ValueError as e:
        return {'type': 'error', 'error': str(e)}
    return {'type': 'error', 'error': f'unknown message type {t!r}'}


def _resolve(msg):
    """A preview: the span, plus `refusal` (the rule) when the job renderer would refuse to send it. The
    request's `seq`, if any, comes back in the reply, errors included."""
    tag = {}
    if 'seq' in msg:
        seq = msg['seq']
        if type(seq) is not int or not 0 <= seq <= SEQ_MAX:
            return {'type': 'error', 'error': f'step rule: seq must be a whole number from 0 to {SEQ_MAX}'}
        tag = {'seq': seq}
    try:
        src = click.source(msg.get('video_id'), msg.get('captions'))
        span = click.resolve(src, msg.get('time'), msg.get('back', 0), msg.get('exclude'))
        try:
            txt, _ = click.span_prefix(src, span)
            refusal, size = None, _size(txt, span)
        except ValueError as e:
            refusal, size = str(e), None
        made = {'transcript_source': src['source_line']} if src.get('source_line') else {}
        if src.get('captions'):                       # the snapshot this preview was made from
            m = src['captions']
            made.update(snapshot_digest=m['digest'], snapshot_id=m['id'], limited=m['limited'], track=m['track'],
                        language=m['language'])                 # no English confirmation any more
        return dict(span, type='span', refusal=refusal, size=size, **made, **tag)
    except ValueError as e:
        return dict({'type': 'error', 'error': str(e)}, **tag)


LINE = re.compile(r'^\[(?:[0-9]+:)?[0-9]{2,}:[0-9]{2}\] «[^»]+»: (.*)$')   # h:mm:ss too; old long minutes


def _size(txt, span):
    """What the preview states before Send: words in the selected passage (source rows), words of transcript in
    the as-heard prefix the agent receives, and an approximate token count for that prefix plus the passage copy in
    job.json (characters / 4, rounded up; the skill's fixed instructions are not counted)."""
    passage = ' '.join(p['words'] for p in span['passage'])
    return {'passage_words': span['passage_words'],          # the words sent (heard, not greyed out)
            'transcript_words': sum(len(m.group(1).split()) for m in map(LINE.match, txt.split('\n')) if m),
            'approx_tokens': math.ceil((len(txt) + len(passage)) / 4)}


def _text(x):
    return x if isinstance(x, str) else ('' if x is None else json.dumps(x, ensure_ascii=False))


def project(card, check, passage=None, words=None, gaps=None, source=None, captions=None, cleanup=None, made=None):
    """Only the card fields the panel shows, per-source live status in claim/source order, and the check summary. The
    passage checked comes from the host's record of the job, never from the card; so does its word count
    (`words`, job.json passage_words); and its recorded gaps (`gaps`, job.json passage_gaps), so Copy can tell a
    gap from a "[…]" said in the transcript. The per-claim counts (live_counts) and the summary's claim lists;
    the provenance (`made`, request.json made_with) as the card's made_with with its line."""
    from live_check import mask, masked
    claims = [c for c in card.get('testable_claims') or [] if isinstance(c, dict)]
    sources = [[s for s in c.get('sources') or [] if isinstance(s, dict)] for c in claims]
    rows = [r for r in (check or {}).get('rows') or [] if isinstance(r, dict)]
    flat = [s for ss in sources for s in ss]
    matched = len(rows) == len(flat) and all(r.get('url') == mask(_text(s.get('url'))) for r, s in zip(rows, flat))
    state = {True: 'found', False: 'missing', None: 'unconfirmed'}
    live = iter([(state.get(r.get('passage_live'), 'unknown'), _text(r.get('reason'))) for r in rows] if matched
                else [('unknown', '')] * len(flat))
    held = {u.get('claim'): _text(u.get('reason')) for u in (check or {}).get('claims_unchecked') or [] if isinstance(u, dict)}
    states = [[next(live) for _ in ss] for ss in sources]            # each claim's sources, in order
    never = lambda x, why: x == 'unknown' or (x == 'unconfirmed' and why == BUDGET)   # never requested
    counts = [{'sources': len(st), 'missing': sum(x == 'missing' for x, _ in st),
               'unread': sum(x == 'unconfirmed' and not never(x, w) for x, w in st),
               'unknown': sum(never(x, w) for x, w in st)}
              for st in states]
    move = card.get('move') if isinstance(card.get('move'), dict) else {}
    pb = card.get('prompted_by') if isinstance(card.get('prompted_by'), dict) else {}
    view = {
        'id': _text(card.get('id')), 'mark_time': _text(card.get('mark_time')),
        'speaker_label': _text(card.get('speaker_label')), 'marked_words': _text(card.get('marked_words')),
        'move': {'label': _text(move.get('label')), 'why': _text(move.get('why'))},
        'prompted_by': {'status': _text(pb.get('status')), 'explanation': _text(pb.get('explanation')),
                        'spans': [{k: _text(s.get(k)) for k in ('quote', 'speaker_label', 'time')}
                                  for s in pb.get('spans') or [] if isinstance(s, dict)]},
        'claims': [dict({'claim': _text(c.get('claim')), 'verdict': _text(c.get('verdict')),
                         'evidence_statement': _text(c.get('evidence_statement')), 'reasoning': _text(c.get('reasoning')),
                         'sources': [{'url': _text(s.get('url')), 'publisher': _text(s.get('publisher')),
                                      'date': _text(s.get('date')), 'passage': _text(s.get('passage')),
                                      **dict(zip(('live', 'live_reason'), x))}
                                     for s, x in zip(ss, st)],
                         'live_counts': k},                                                     # from the host
                        **({'verdict': 'not checked', 'agent_verdict': _text(c.get('verdict')),   # never looks checked
                            'not_checked_reason': held[i]} if i in held else {}))
                   for i, (c, ss, st, k) in enumerate(zip(claims, sources, states, counts), 1)],
        'limits': _text(card.get('limits')),
    }
    if isinstance(source, str) and source:            # the transcript's source line, from the host's record
        view['transcript_source'] = source
    if isinstance(captions, dict):                    # from the host's record, never the card
        import cleanup as clean
        sp = captions.get('speaker') if isinstance(captions.get('speaker'), dict) else {}
        view['captions'] = {
            'speaker': _text(sp.get('line')), 'speaker_set_by': _text(sp.get('set_by')),
            'timing': 'caption timing estimated, not checked by ear',
            'skips': [{'before_piece': x.get('before_piece'), 'text': _text(x.get('text')), 'reason': _text(x.get('reason')),
                       'from_s': x.get('from_s'), 'to_s': x.get('to_s')}                   # the numeric bounds kept
                      for x in captions.get('passage_skips') or [] if isinstance(x, dict)
                      and type(x.get('before_piece')) is int and all(type(x.get(k)) in (int, float) and bj.number(x[k])
                                                                     for k in ('from_s', 'to_s'))],
            'cleanup': clean.statement(cleanup if isinstance(cleanup, dict) else captions.get('cleanup')),
            'fixes': [clean.shown(f) for f in ((cleanup or {}).get('fixes') or []) if isinstance(f, dict)]
            if isinstance(cleanup, dict) and cleanup.get('state') == 'applied' else []}
        import captions as caption_source               # from the host's record and the card
        view['captions'].update(caption_source.language_lines(captions.get('language'), card.get('caption_language')))
        view['captions']['limited'] = caption_source.limit_texts(captions.get('limited'))
        if isinstance(captions.get('track'), dict):     # this build's words for the recorded track
            view['transcript_source'] = caption_source.source_line(captions)
    view['made_with'] = dict(made, line=made_line(made)) if isinstance(made, dict) else {'line': made_line(None)}
    warn = [w for w in (version_warning(made), harness_warning(made)) if w]    # Claude Code's version
    if warn:                                          # the extension that recorded the captions is not this host
        view['made_with']['warning'] = ' '.join(warn)
    if isinstance(passage, list):
        view['passage'] = [{'speaker_label': _text(p.get('speaker_label')), 'inferred': p.get('inferred') is True,
                            'time': _text(p.get('time')), 'words': _text(p.get('words'))}
                           for p in passage if isinstance(p, dict)]
        view['passage_size'] = passage_size(view['passage'], words)   # from the host's record
        if isinstance(gaps, list):
            view['passage_gaps'] = [g for g in gaps if isinstance(g, list) and len(g) == 2
                                    and all(type(x) is int for x in g)]   # from the host's record
    keys = ('quotes_ok', 'quotes_total', 'passages_saved_ok', 'passages_total', 'passages_live_ok',
            'passages_live_missing', 'passages_unconfirmed')
    summary = {k: (check or {}).get(k) for k in keys}
    for key, n in (('live_not_found', 'missing'), ('live_not_read', 'unread'), ('live_not_checked', 'unknown')):
        summary[key] = [i for i, k in enumerate(counts, 1) if k[n]]          # by claim number, never "problems"
    if held:
        summary['claims_unchecked'] = len(held)           # claims shown as not checked
    return masked(view), summary                      # no user information in anything the panel shows


def passage_size(pieces, words=None):
    """The passage sent, from the host's record of the job: words, pieces (voice turns) and the start time of its
    first piece. The word count is the one stored with the selection (one per transcript word, whatever its
    spelling); only a record without it is counted here (gap markers are not words)."""
    if type(words) is not int or words < 0:
        words = len([w for p in pieces for w in p['words'].split() if w != click.GAP])
    return {'words': words, 'pieces': len(pieces), 'start': pieces[0]['time'] if pieces else ''}


def _job_dir(job):
    """The folder of a job token the host made, or None: a token of the old form is still read, but a job
    folder that is a symbolic link is never served (no path from the page, or from a planted link, is trusted)."""
    if not isinstance(job, str) or not JOB_ID.fullmatch(job):
        return None
    d = runs() / job
    return None if d.is_symlink() else d


def _switched_off(entry):
    """A harness that is set up (its program filled from the install record) but not switched on: the
    panel says so in plain words."""
    import user_config
    return (isinstance(entry, dict) and entry.get(user_config.ROLE) in ('codex', 'claude')
            and entry['cmd'][0] not in user_config.PROGRAMS and entry.get('offered') is not True)


def _unset(entry, role='codex'):
    """A Codex entry whose placeholders could not be filled (no valid install record). `role` 'claude'
    asks the same of a Claude Code entry; one that is not set up is left out of the panel's off list (Claude Code is
    optional), and the install line is shown only when no harness at all is set up."""
    import user_config
    return (isinstance(entry, dict) and entry.get(user_config.ROLE) == role
            and entry['cmd'][0] == {'codex': user_config.CODEX, 'claude': user_config.CLAUDE}[role])


def _end(d):
    """Who ended the agent's phase (agent-end.json: how = stop, exited or timeout), or None."""
    e = _read(d / END)
    return e if isinstance(e, dict) and e.get('how') in ('stop', 'exited', 'timeout') else None


def _claim_end(d, record):
    """Create agent-end.json only if it is absent, with its content already in place (a temporary file linked to
    the name: one atomic step). True if this call created it; False if it was there (the other side won)."""
    tmp = d / f'.{END}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp'
    tmp.write_text(json.dumps(record), encoding='utf-8')
    try:
        os.link(tmp, d / END)
        return True
    except FileExistsError:
        return False
    finally:
        tmp.unlink()


def _worker(d):
    """The worker's record (start.json, else spawn.json) if that process still runs, else None; and whether any
    worker record exists at all."""
    start = _read(d / 'start.json') or _read(d / 'spawn.json')
    alive = _alive_rec(start)
    return (start if alive else None), isinstance(start, dict)


def _orphan(d):
    """The card agent's record (agent.json) when the agent still runs, identified by its pid and its start
    time (never by the pid alone), else None."""
    a = _read(d / AGENT)
    return a if _alive_rec(a) else None


def _state(d):
    """One job's state from the host's own files only: (state, final record or None, details). States: done,
    failed, cancelled (final.json); running (a live worker; phase agent or checking from agent-end.json); stopped
    (stopped without a result: no final record and no live worker, also no worker record at all; `agent_running`
    when its agent still runs)."""
    final = _read(d / 'final.json')
    if isinstance(final, dict):
        o = final.get('outcome')
        return ('done' if o == 'done' else 'cancelled' if o == 'cancelled' else 'failed'), final, {}
    w, _ = _worker(d)
    end = _end(d)
    if w is not None:
        return 'running', None, {'phase': 'checking' if end and end['how'] != 'stop' else 'agent', 'worker': w,
                                 'stopping': bool(end and end['how'] == 'stop')}
    return 'stopped', None, {'agent_running': _orphan(d) is not None and not end}


def status(job):
    d = _job_dir(job)
    if d is None:
        return {'type': 'error', 'error': 'bad job id' if not (isinstance(job, str) and JOB_ID.fullmatch(job))
                else 'no such job'}
    req = _read(d / 'request.json')
    if not isinstance(req, dict) or not req:            # a request.json that is not an object
        return {'type': 'error', 'error': 'no such job'}
    for attempt in (1, 2):
        final = _read(d / 'final.json')
        if isinstance(final, dict):           # the worker's final record is the whole answer
            base = {'job': job, 'harness': req.get('harness'), 'elapsed_s': final.get('seconds'), 'folder': str(d)}
            if final.get('outcome') == 'done':
                if isinstance(final.get('card'), dict) and isinstance(final.get('summary'), dict):
                    return _fit(dict(base, type='done', card=final['card'], summary=final['summary']))
                return dict(base, type='failed', reason='invalid final record', fails=[])
            if final.get('outcome') == 'cancelled':          # its own type, never "failed" with no reason
                return _fit(dict(base, type='cancelled', reason=_text(final.get('reason')) or STOPPED,
                                 cancelled_at=final.get('cancelled_at'), made_line=made_line(final.get('made_with'))))
            return _fit(dict(base, type='failed', reason=_text(final.get('reason')),
                             fails=[_text(f) for f in final.get('fails') or []]))
        if attempt == 2:
            break
        start = _read(d / 'start.json') or _read(d / 'spawn.json')
        if _alive_rec(start):
            end = _end(d)
            return {'type': 'running', 'job': job, 'harness': req.get('harness'), 'folder': str(d),
                    'elapsed_s': round(time.time() - float(start.get('started', time.time())), 1),
                    'phase': 'checking' if end and end['how'] != 'stop' else 'agent',          # Stop only in agent
                    **({'stopping': True} if end and end['how'] == 'stop' else {})}
    if _orphan(d) is not None and not _end(d):        # the worker is gone but its agent still runs
        return {'type': 'orphaned', 'job': job, 'harness': req.get('harness'), 'folder': str(d),
                'reason': 'the worker stopped without a final result, but its card agent is still running; Stop ends it'}
    return {'type': 'crashed', 'job': job, 'harness': req.get('harness'), 'folder': str(d),
            'reason': 'the worker stopped without a final result'}


def stop(job):
    """The viewer's Stop. Refused once the card has finished or its agent has exited (the host's checks
    are never interrupted); a second Stop says it is already stopping. With a live worker the handler only creates
    agent-end.json; the worker then ends its own agent and records "cancelled". With the worker gone and its agent
    still running the host ends that agent's process group, identified by its recorded pid and start time, and
    records "cancelled" itself; with nothing running it is refused."""
    d = _job_dir(job)
    if d is None or not isinstance(_read(d / 'request.json'), dict):
        return {'type': 'error', 'error': 'bad job id' if not (isinstance(job, str) and JOB_ID.fullmatch(job))
                else 'no such job'}
    req = _read(d / 'request.json')
    refuse = lambda why: {'type': 'not-stopped', 'job': job, 'reason': why}
    for _ in (1, 2):
        if isinstance(_read(d / 'final.json'), dict):
            return refuse(FINISHED)
        end = _end(d)
        if end and end['how'] != 'stop' and _worker(d)[0] is None:      # the worker died while checking
            return refuse(NOTHING_RUNS)
        if end:
            return ({'type': 'stopping', 'job': job, 'already': True} if end['how'] == 'stop' else refuse(CHECKING))
        w, _ = _worker(d)
        if w is not None:
            if _claim_end(d, {'how': 'stop', 'at': time.time()}):
                return {'type': 'stopping', 'job': job}
            continue                                   # the worker's "exited" landed first: read it again
        a = _orphan(d)
        if a is None:
            return refuse(NOTHING_RUNS)
        if not _claim_end(d, {'how': 'stop', 'at': time.time()}):
            continue
        if _alive_rec(a):                              # checked again just before the signal
            _kill_group(a['pid'])
        _final(d, {'outcome': 'cancelled', 'reason': STOPPED + ' (the worker had stopped; the host ended its agent)',
                   'cancelled_at': _end(d)['at'], 'seconds': 0}, req)
        return {'type': 'stopping', 'job': job}
    return refuse(CHECKING)


def running_agents():
    """The jobs whose card agent still runs or is about to: no final record, no agent-end.json, and a
    live worker or a live orphaned agent. Finished cards and cards being checked do not count."""
    n = 0
    for d in _job_dirs():
        if isinstance(_read(d / 'final.json'), dict) or _end(d):
            continue
        w, _ = _worker(d)
        if w is not None or _orphan(d) is not None:
            n += 1
    return n


def quota_warning(anyway):
    """The third-card warning, decided by the host at Send before anything is written; advice, not a lock (two
    Sends in the same second from two tabs can both see one running card)."""
    import user_config
    if anyway or not user_config.read_settings()['quota_warning']:
        return None
    n = running_agents()
    return {'type': 'quota-warning', 'running': n} if n >= WARN_FROM else None


def _job_dirs():
    """The job folders the host made: real folders (never a link) named by a host token, holding a request."""
    root = runs()
    if not root.is_dir() or root.is_symlink():
        return []
    return [d for d in root.iterdir() if TOKEN.fullmatch(d.name) and d.is_dir() and not d.is_symlink()
            and (d / 'request.json').is_file() and not (d / 'request.json').is_symlink()]


def jobs():
    """The reopen list: the last LIST_MAX jobs from any video, newest first by the host's own request time, each
    with the video, the Mark time, the start time and its state; plus whether the third-card warning is on."""
    import user_config
    rows = []
    for d in _job_dirs():
        req = _read(d / 'request.json')
        if not isinstance(req, dict) or type(req.get('requested')) not in (int, float) or not math.isfinite(req['requested']):
            continue                                   # a time that is not finite is skipped
        made = req.get('made_with') if isinstance(req.get('made_with'), dict) else {}
        mark = made.get('mark_s') if type(made.get('mark_s')) in (int, float) else req.get('cutoff_s')
        if type(mark) in (int, float) and not math.isfinite(mark):
            continue
        rows.append((req['requested'], d, req, made, mark))
    rows.sort(key=lambda r: (r[0], r[1].name), reverse=True)
    out = []
    for requested, d, req, made, mark in rows[:LIST_MAX]:
        state, _, info = _state(d)
        out.append(dict({'job': d.name, 'video_id': _text(req.get('video_id') or made.get('video_id')),
                         'mark_s': mark if type(mark) in (int, float) else None, 'requested': requested,
                         'state': state, 'harness': _text(req.get('harness'))},
                        **({'phase': info['phase']} if state == 'running' else {}),
                        **({'agent_running': True} if info.get('agent_running') else {})))
    return {'type': 'jobs', 'jobs': out, 'quota_warning': user_config.read_settings()['quota_warning']}


def reply_size(obj):
    """Bytes of a reply as native_host.encode sends it (without the 4-byte length)."""
    return len(json.dumps(obj, ensure_ascii=False, allow_nan=False).encode('utf-8'))


def _short(v, limit, items):
    """Strings cut to `limit` characters and lists to `items`; a link target ("url") is kept whole or dropped
    (then "url_omitted": true), never cut."""
    if isinstance(v, str):
        return v if len(v) <= limit else v[:limit] + ' […]'
    if isinstance(v, list):
        return [_short(x, limit, items) for x in v[:items]]
    if isinstance(v, dict):
        out = {}
        for k, x in v.items():
            if k == 'url' and isinstance(x, str) and len(x) > limit:
                out.update(url='', url_omitted=True)
            else:
                out[k] = _short(x, limit, items)
        return out
    return v


def _fit(reply):
    """The reply as it will be sent, if it fits one native message; otherwise the same reply with its card (or
    reason and problems) shortened, marked "truncated", naming the run folder, where final.json holds it whole. A
    shortened card says what was left out ("shortened": texts cut to text_chars characters, lists to list_items).
    Masked as a whole before anything is cut, so an old record's user information never survives as a fragment."""
    reply = _masked(reply)
    if reply_size(reply) <= MAX_REPLY:
        return reply
    keep = ('type', 'job', 'harness', 'elapsed_s', 'folder')
    for limit, items in ((2000, 30), (300, 10), (60, 3)):
        r = dict({k: _short(v, limit, items) for k, v in reply.items() if k not in keep},
                 **{k: reply[k] for k in keep if k in reply}, truncated=True)
        if isinstance(r.get('card'), dict):
            r['card'] = dict(r['card'], truncated=True, shortened={'text_chars': limit, 'list_items': items})
            if isinstance(reply['card'].get('passage_size'), dict):     # counts and times are never shortened
                r['card']['passage_size'] = reply['card']['passage_size']
            if isinstance(reply['card'].get('passage_gaps'), list):     # nor the recorded gaps
                r['card']['passage_gaps'] = reply['card']['passage_gaps']
            if isinstance(reply['card'].get('made_with'), dict):        # nor the provenance line
                r['card']['made_with'] = reply['card']['made_with']
        if isinstance(reply.get('summary'), dict):                      # nor the host's counts and lists
            r['summary'] = reply['summary']
        if reply_size(r) <= MAX_REPLY:
            return r
    last = {k: reply[k] for k in keep if k in reply}           # not reached with a card the host has checked
    if isinstance(reply.get('card'), dict):
        last.update(card={'truncated': True, 'shortened': {'text_chars': 0, 'list_items': 0},
                          'limits': 'open final.json in the run folder'}, summary={})
    return dict(last, reason='the result is too large to show here; open final.json in the run folder', truncated=True)


def _cancelled(d):
    """The worker's record of a stop the viewer asked for (agent-end.json how = stop)."""
    end = _end(d) or {}
    return {'outcome': 'cancelled', 'reason': STOPPED, 'cancelled_at': end.get('at')}


def _run_harness(H, job, timeout, model=None, effort=None):
    """Run the harness in its own process group; on timeout the whole group is killed. Returns the exit code
    or a failed record. The agent's pid and start time go to agent.json after the launch; the worker
    waits in steps of STEP_S, and when the viewer's stop is in agent-end.json it ends its own child's group (never a
    pid read from a file) and returns the cancelled record. When the agent exits (or times out) the worker claims
    agent-end.json; if the stop was there first the job is cancelled, else the checks run and nothing reads the
    marker again."""
    d = job.parent
    if (_end(d) or {}).get('how') == 'stop':            # a stop before the launch: nothing is started
        return _cancelled(d)
    prompt = (job / 'JOB.md').read_text()
    cmd = command_for(H, prompt, job, model, effort)   # one pass, as every caller builds it
    env = harness_env(H)
    _atomic(job.parent / 'launch.json', {'command': cmd[0], 'PATH': env['PATH'], 'cwd': str(job),
                                         'env_names': sorted(env)})   # before launch; names only
    out = d / REPORT if _role(H) == 'claude' else job / '_harness' / 'stdout.txt'   # outside job/
    try:                                    # the report is created only if absent, never through a link
        so_file = (os.fdopen(os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), 'w')
                   if _role(H) == 'claude' else open(out, 'w'))
    except OSError as e:
        return {'outcome': 'failed', 'reason': f'launch error: {out.name} could not be created ({e.strerror or e})'}
    with so_file as so, open(job / '_harness' / 'stderr.txt', 'w') as se:
        try:
            p = subprocess.Popen(cmd, cwd=job, stdout=so, stderr=se, stdin=subprocess.DEVNULL, env=env,
                                 start_new_session=True)
        except (FileNotFoundError, PermissionError):
            return {'outcome': 'failed', 'reason': f'launch error: {cmd[0]} not found or not executable'}
        except OSError as e:
            return {'outcome': 'failed', 'reason': f'launch error: {e}'}
        _atomic(d / AGENT, _stamp(p.pid))
        deadline = time.monotonic() + timeout
        while True:
            try:
                rc = p.wait(timeout=max(0.0, min(STEP_S, deadline - time.monotonic())))
            except subprocess.TimeoutExpired:
                if (_end(d) or {}).get('how') == 'stop':
                    _kill_group(p.pid)                      # our own unreaped child: its pid cannot be reused
                    p.wait()
                    return _cancelled(d)
                if time.monotonic() < deadline:
                    continue
                _kill_group(p.pid)
                p.wait()
                if not _claim_end(d, {'how': 'timeout', 'at': time.time()}):
                    return _cancelled(d)                    # the stop came first
                return {'outcome': 'failed', 'reason': f'timeout after {timeout} s'}
            if not _claim_end(d, {'how': 'exited', 'exit': rc, 'at': time.time()}):
                return _cancelled(d)                        # the stop was accepted while the agent still ran
            return rc


def report(d):
    """Claude Code's own JSON report (agent-report.json beside the job folder): the object, or None when it
    is absent, a link, larger than REPORT_MAX or not one JSON object."""
    try:
        fd = os.open(d / REPORT, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
    except OSError:
        return None
    with os.fdopen(fd, 'rb') as f:
        raw = f.read(REPORT_MAX + 1)
    try:
        doc = json.loads(raw.decode('utf-8')) if len(raw) <= REPORT_MAX else None
    except ValueError:
        return None
    return doc if isinstance(doc, dict) else None


def answered(doc):
    """The models Claude Code's report names for this run, read from its "modelUsage" field by
    that name only (where a live run found it), or None when the field is missing or not of the recorded shape: an
    object of 1 to USAGE_MAX models, each a short plain name whose value is an object holding outputTokens, a whole
    number of 0 or more. {"main": the model or models with the most output tokens (the model that wrote most of the
    answer; more than one only on a tie, when the card cannot tell which), "helpers": every other model (Claude Code
    reads a fetched page with a separate model call), "output_tokens": {name: outputTokens}}, in the report's order."""
    usage = doc.get(USAGE) if isinstance(doc, dict) else None
    if not (isinstance(usage, dict) and 0 < len(usage) <= USAGE_MAX):
        return None
    tokens = {}
    for name, v in usage.items():
        n = v.get('outputTokens') if isinstance(v, dict) else None
        if not (isinstance(name, str) and MODEL_NAME.fullmatch(name) and type(n) is int and n >= 0):
            return None
        tokens[name] = n
    top = max(tokens.values())
    return {'main': [k for k, n in tokens.items() if n == top], 'helpers': [k for k, n in tokens.items() if n != top],
            'output_tokens': tokens}


def _said(d):
    """Claude Code's own words on a failed run (its report's result), masked and shortened, or ''."""
    doc = report(d)
    r = doc.get('result') if isinstance(doc, dict) else None
    return f'; Claude Code said: {_mask(r)[:300]}' if isinstance(r, str) and r.strip() else ''


def _with_answer(d, H, made):
    """The request's made_with with model_answered and its source from Claude Code's report only.
    model_answered is the main model (two or more only on a tie), model_helpers the others, and
    model_output_tokens each model's output tokens; all None with "not reported" when the report does not say."""
    if not isinstance(made, dict) or _role(H) != 'claude':
        return made
    a = answered(report(d))
    if a is None:
        return dict(made, model_answered=None, model_helpers=None, model_output_tokens=None,
                    model_answered_source='not reported')
    return dict(made, model_answered=a['main'], model_helpers=a['helpers'], model_output_tokens=a['output_tokens'],
                model_answered_source=ANSWERED_SOURCE)


def _checked(job, rc, made=None):
    """The final record for a harness that exited: host checks on the host's copy, then the card as shown.
    `made` is the request's made_with."""
    if rc != 0:
        return {'outcome': 'failed', 'reason': f'harness exit code {rc}' + _said(job.parent), 'exit': rc}
    import live_check
    sent = live_check.sent_dir(job)
    chk = live_check.run(job, sent)                  # this check's own result, never a check.json from before
    host = live_check.host_dir(job)
    if not isinstance(chk, dict) or not isinstance(chk.get('fails'), list):
        return {'outcome': 'failed', 'reason': 'missing or unreadable check result', 'exit': rc}
    raw = {'unmasked_originals': chk['unmasked_originals']} if chk.get('unmasked_originals') else {}
    fails = [_text(f) for f in chk['fails']]
    if chk.get('card') is not True:
        return dict({'outcome': 'failed', 'reason': _text(chk.get('reason')) or 'missing or invalid card',
                     'fails': fails[:20], 'exit': rc}, **raw)
    if fails:
        return dict({'outcome': 'failed', 'reason': f'failed checks: {len(fails)} problem(s)', 'fails': fails[:20],
                     'exit': rc}, **raw)
    card = _read(host / 'check' / 'out' / 'card.json')
    if not isinstance(card, dict):
        return {'outcome': 'failed', 'reason': 'missing or unreadable check result', 'exit': rc}
    sent_job = _read(host / 'check' / 'job.json')
    sent_job = sent_job if isinstance(sent_job, dict) else {}
    view, summary = project(card, chk, sent_job.get('passage'), sent_job.get('passage_words'),
                            sent_job.get('passage_gaps'), sent_job.get('transcript_source'), sent_job.get('captions'),
                            _read(live_check.sent_dir(job) / 'cleanup.json'), made)
    return dict({'outcome': 'done', 'exit': rc, 'card': view, 'summary': summary}, **raw)


def proposal(token):
    """The state of a start proposal, read from its final record."""
    if not isinstance(token, str) or not JOB_ID.fullmatch(token):
        return {'type': 'error', 'error': 'bad proposal token'}
    d = proposals() / token
    if not isinstance(_read(d / 'request.json'), dict):
        return {'type': 'error', 'error': 'no such proposal'}
    for attempt in (1, 2):
        final = _read(d / 'final.json')
        if isinstance(final, dict):
            if final.get('outcome') == 'done' and type(final.get('back')) is int:
                return {'type': 'proposal', 'token': token, 'back': final['back'], 'first': final.get('first'),
                        'start_time': _text(final.get('start_time')), 'reason': _text(final.get('reason')),
                        'elapsed_s': final.get('seconds')}
            return {'type': 'proposal-failed', 'token': token, 'reason': _text(final.get('reason'))}
        if attempt == 2:
            break
        start = _read(d / 'start.json') or _read(d / 'spawn.json')
        if _alive_rec(start):
            return {'type': 'proposal-running', 'token': token,
                    'elapsed_s': round(time.time() - float(start.get('started', time.time())), 1)}
    return {'type': 'proposal-failed', 'token': token, 'reason': 'the proposal stopped without an answer'}


def _boundary_shown(profile, d, job):
    """True only if, under this profile, a file just written next to the job folder cannot be read and the job
    folder's schema can (so the boundary is in force on this machine, now)."""
    probe = d / 'probe.txt'
    token = uuid.uuid4().hex
    probe.write_text(token)
    try:
        out = subprocess.run([SANDBOX, '-p', profile, '/bin/cat', str(probe)], capture_output=True, timeout=30,
                             stdin=subprocess.DEVNULL)
        mine = subprocess.run([SANDBOX, '-p', profile, '/bin/cat', str(job / 'schema.json')], capture_output=True,
                              timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return False
    finally:
        probe.unlink()
    return (out.returncode != 0 and token.encode() not in out.stdout and mine.returncode == 0
            and mine.stdout == (job / 'schema.json').read_bytes())


def _propose(d, req):
    """Run one proposal: the harness's proposal command inside its read boundary, then the host's validation of
    the answer against the clicked sentence's prefix (click.proposed_back). Returns the final record."""
    H = harness(req['harness'])
    P = proposer(H)
    if P is None:
        return {'outcome': 'failed', 'reason': f"proposal rule: {req['harness']} cannot propose a start"}
    why = propose_problem(P)
    if why:
        return {'outcome': 'failed', 'reason': f"proposal rule: {req['harness']} cannot propose a start: {why}"}
    timeout = P.get('timeout_s', PROPOSE_TIMEOUT_S)
    if type(timeout) is not int or not 1 <= timeout <= 600:
        raise ValueError('propose timeout_s must be a whole number of seconds from 1 to 600')
    job = d / 'job'
    profile = sandbox_profile(P, job)
    if not _boundary_shown(profile, d, job):
        return {'outcome': 'failed', 'reason': 'proposal rule: the read boundary could not be shown on this machine'}
    prompt = (d / 'prompt.txt').read_text(encoding='utf-8')
    cmd = [SANDBOX, '-p', profile] + [_fill(c, {'prompt': prompt, 'job': str(job)}) for c in P['cmd']]
    env = dict(harness_env(H), TMPDIR=str(job / 'tmp') + '/')
    _atomic(d / 'launch.json', {'command': cmd[3], 'sandbox': SANDBOX, 'profile': profile, 'PATH': env['PATH'],
                                'TMPDIR': env['TMPDIR'], 'cwd': str(job)})
    with open(job / '_harness' / 'stdout.txt', 'w') as so, open(job / '_harness' / 'stderr.txt', 'w') as se:
        try:
            p = subprocess.Popen(cmd, cwd=job, stdout=so, stderr=se, stdin=subprocess.DEVNULL, env=env,
                                 start_new_session=True)
        except OSError:
            return {'outcome': 'failed', 'reason': f'launch error: {cmd[3]} not found or not executable'}
        try:
            rc = p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_group(p.pid)
            p.wait()
            return {'outcome': 'failed', 'reason': f'the proposal timed out after {timeout} s'}
    if rc != 0:
        return {'outcome': 'failed', 'reason': f'the proposal harness exited with code {rc}'}
    import live_check
    log = live_check.read_confined(job, '_harness/stdout.txt', MAX_EVENT_BYTES)
    held = []                                         # labelled from the bytes the host reads anyway
    if log is not None:
        live_check._held(held, '_harness/stdout.txt', log)
    calls, why = tool_calls(log)
    if why:                                           # the harness's own event log decides, never its answer
        return dict({'outcome': 'failed', 'reason': f"proposal rule: the proposal's event log cannot show that no tool "
                                                    f'was called ({why})'}, **_originals(held))
    if calls:
        return dict({'outcome': 'failed', 'reason': f"proposal rule: the proposal made a tool call ({', '.join(calls)})"},
                    **_originals(held))
    raw = live_check.read_confined(job, '_harness/answer.json', MAX_ANSWER_BYTES)
    if raw is None:
        return dict({'outcome': 'failed', 'reason': 'the proposal harness gave no answer'}, **_originals(held))
    live_check._held(held, '_harness/answer.json', raw)
    final = _answered(req, raw)
    final.update(_originals(held))
    return final


def _originals(held):
    return {'unmasked_originals': held} if held else {}


def _answered(req, raw):
    """The final record for a proposal answer the host has read: the host's validation against the clicked sentence."""
    try:
        answer = json.loads(raw.decode('utf-8'))
    except ValueError:
        return {'outcome': 'failed', 'reason': 'proposal rule: the answer is not JSON'}
    src = click.source(req['video_id'])
    span = click.resolve(src, req['time'])
    if (span['first'], span['last']) != (req['first'], req['last']):
        return {'outcome': 'failed', 'reason': 'proposal rule: the transcript changed since the mark'}
    try:
        back = click.proposed_back(src, span, answer)
    except ValueError as e:
        return {'outcome': 'failed', 'reason': str(e)}
    sel = click.resolve(src, req['time'], back)
    return {'outcome': 'done', 'back': back, 'first': sel['first'], 'start_time': sel['passage'][0]['time'],
            'reason': answer['reason'].strip()}


def _card(d, req):
    """Run one card job: the harness, then the host checks. Returns the final record."""
    H = harness(req['harness'])
    timeout = H.get('timeout_s', DEFAULT_TIMEOUT_S)
    if type(timeout) is not int or not 1 <= timeout <= 86400:
        raise ValueError('timeout_s must be a whole number of seconds from 1 to 86400')
    job = d / 'job'
    sent = _read(job.parent / (job.name + '.sent') / 'job.json') or {}
    plan = (sent.get('captions') or {}).get('cleanup') if isinstance(sent.get('captions'), dict) else None
    if (_end(d) or {}).get('how') == 'stop':          # a stop that came early starts nothing
        return _cancelled(d)
    if isinstance(plan, dict) and plan.get('state') == 'pending':     # once, before the card, never retried
        import live_check
        live_check.record_cleanup(job, _cleanup(d, req, H))
    (job / '_harness').mkdir()
    rc = _run_harness(H, job, timeout, req.get('model'), req.get('effort'))
    made = _with_answer(d, H, req.get('made_with'))     # read after the run, from outside job/ only
    final = rc if isinstance(rc, dict) else _checked(job, rc, made)
    if made is not req.get('made_with'):
        final['made_with'] = made
    return final


def _cleanup(d, req, H):
    """One clean-up run for a caption job, in its own folder d/cleanup (schema.json, _harness/, tmp/ only), under
    the proposal's read boundary and event-log audit; the prompt holds the selected raw fragments and the title only.
    Any failure is a result with no fix (the card proceeds on the raw captions)."""
    import cleanup
    import live_check
    C = H.get('cleanup') if isinstance(H.get('cleanup'), dict) else {}
    base = {'state': 'refused', 'fixes': [], 'rejected': []}
    why = propose_problem(C) if C else 'this harness has no clean-up command'
    if why:
        return dict(base, reason=why)
    timeout = C.get('timeout_s', PROPOSE_TIMEOUT_S)
    if type(timeout) is not int or not 1 <= timeout <= 600:
        return dict(base, reason='clean-up timeout_s must be a whole number of seconds from 1 to 600')
    sent = _read(live_check.sent_dir(d / 'job') / 'job.json') or {}
    held = (sent.get('captions') or {}).get('cleanup_input') if isinstance(sent.get('captions'), dict) else None
    if not isinstance(held, dict) or not isinstance(held.get('fragments'), list):
        return dict(base, reason='the clean-up input was not recorded')
    frags = held['fragments']
    w = d / 'cleanup' / 'job'
    (w / '_harness').mkdir(parents=True)
    (w / 'tmp').mkdir()
    (w / 'schema.json').write_bytes(cleanup.schema_bytes())
    text = cleanup.prompt(frags, held.get('title'))
    (d / 'cleanup' / 'prompt.txt').write_text(text, encoding='utf-8')
    profile = sandbox_profile(C, w)
    if not _boundary_shown(profile, d / 'cleanup', w):
        return dict(base, reason='the read boundary could not be shown on this machine')
    if command_problem(C):
        return dict(base, reason=command_problem(C))
    cmd = [SANDBOX, '-p', profile] + [_fill(c, {'prompt': text, 'job': str(w)}) for c in C['cmd']]
    env = dict(harness_env(H), TMPDIR=str(w / 'tmp') + '/')
    with open(w / '_harness' / 'stdout.txt', 'w') as so, open(w / '_harness' / 'stderr.txt', 'w') as se:
        try:
            p = subprocess.Popen(cmd, cwd=w, stdout=so, stderr=se, stdin=subprocess.DEVNULL, env=env,
                                 start_new_session=True)
        except OSError:
            return dict(base, reason=f'launch error: {C["cmd"][0]} not found or not executable')
        try:
            rc = p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_group(p.pid)
            p.wait()
            return dict(base, reason=f'the clean-up timed out after {timeout} s')
    if rc != 0:
        return dict(base, reason=f'the clean-up harness exited with code {rc}')
    log = live_check.read_confined(w, '_harness/stdout.txt', MAX_EVENT_BYTES)
    raw = live_check.read_confined(w, '_harness/answer.json', MAX_ANSWER_BYTES)
    try:
        answer = json.loads(raw.decode('utf-8')) if raw is not None else None
    except ValueError:
        answer = None
    return cleanup.apply(frags, answer, log)


def work(d):
    """Detached worker: one job folder, one harness run, the host checks, one final record. A proposal folder (its
    request has purpose "propose") gets one proposal run instead."""
    d = pathlib.Path(d).resolve()
    t0 = time.time()
    _atomic(d / 'start.json', dict(_stamp(os.getpid()), started=t0))
    final = {'outcome': 'failed', 'reason': 'worker error'}
    req = None
    try:
        req = json.loads((d / 'request.json').read_text())   # read once, before the run, and used at the end
        final = _propose(d, req) if req.get('purpose') == 'propose' else _card(d, req)
    except Exception as e:  # recorded, never silent
        final = {'outcome': 'failed', 'reason': f'worker error: {type(e).__name__}: {e}'}
    final['seconds'] = round(time.time() - t0, 1)
    _final(d, final, req)                             # made_with, the agent's folder named, masked


if __name__ == '__main__':
    work(sys.argv[1])
