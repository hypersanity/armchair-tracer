#!/usr/bin/env python3
"""Host side, the floor: re-check a finished card independently of the harness.

The agent's own self-check (the skill's check_card.py) is run again here on the host's copies, and every cited page is
fetched again by plain code, so a card is never shown on the agent's word alone. run(job) does, in order:
1. Checks the host's record of what it sent first (record_problem): a job the bridge made needs its record
   <job>.sent/ (written before launch; job.json and prefix.txt), with a readable mark and passage; otherwise the card
   is refused before anything is staged, replaced, read for the card or fetched, and an earlier host folder is kept.
2. Copies what the checks read into a host-owned folder next to the job, <job>.host/ (never inside the job, which the
   agent can write): the card, job.json, prefix.txt from the host's record, and each evidence file that passes the
   source rules (a regular file, no symlink on the way, directly inside out/evidence/, whose first line is exactly the
   cited URL). A card whose id, mark time, voice or marked words differ from what was sent fails before any fetch.
3. Checks the card against the skill's card schema (the host's copy), then runs check_card on that copy: quotes in the
   transcript under the right voice, passages in the saved files. For a job sent from the overlay, each claim's quote
   must lie in one unbroken stretch of the passage the viewer selected; the gap markers the host recorded
   (job.json passage_gaps) are hard boundaries, and a passage whose gaps cannot be told apart from a "[…]" said in the
   transcript fails. A caption job's speaker fields follow check_card's rule 6.
4. Re-fetches every cited URL with curl and checks each passage on the host's own copy of the live page (PDFs to text
   with macOS PDFKit via extract-pdfs.js). Only http(s) URLs without a user name or password whose host resolves to
   public addresses only, on the first request and on every redirect (followed here, at most 5); curl connects to the
   address checked (--resolve) and ignores proxies and its startup file. "Public" is an explicit table of
   special-purpose ranges (IANA registries), not the interpreter's is_global. The HTTP status decides first: an error
   status is 'unconfirmed' with the status, never found or missing. A source that breaks a source rule is a problem,
   never found; a page that cannot be read (too slow, too many redirects, no readable text) is 'unconfirmed' with its
   reason.
5. One budget for the whole check (CHECK_S, CHECK_BYTES, MAX_FETCHES, MAX_SOURCE_ROWS): every byte fetched,
   extracted or read from a saved file is charged as it is read; once the budget runs out the remaining sources are
   'unconfirmed (check budget ran out)' and the card still finishes.
   What it does not cap: the work of decoding HTML markup that yields no text, and PDFKit building a page whose
   character count fits but whose UTF-8 bytes do not (that page is built, then refused). A claim none of whose sources
   was checked within the budget is listed in claims_unchecked.
6. Masking: every text the host keeps, logs or shows has URL user information replaced (mask, also where HTML
   character references hide it), as a whole before it is shortened; matching runs on the agent's own bytes in memory,
   so masking never makes two passages equal. A kept evidence copy that would no longer hold the passage found is
   withheld and named (copies_withheld); the agent's own files that hold user information are listed as
   unmasked_originals. A fetched PDF and the helper's raw text are staged only in the application's own folder,
   <temporary folder>/armchair-tracer (0700, this user's), in a folder the host names and marks (STAGE_MARK), removed
   when the page is done; stale staging folders an interrupted check left are swept before the next check.
7. Writes <job>.host/check.json (one reconciled result per source row, the gap rule's state, the job folder named as
   not checked for private data) and prints a one-line summary, the gap rule's state and each problem; the command
   line exits 0 only when there is no problem.
A job made outside the bridge (no record, no passage) is checked against its own copies.
"""
import json, re, subprocess, pathlib, hashlib, html, ipaddress, os, shutil, socket, stat, sys, tempfile, threading, time, urllib.parse
from bisect import bisect_right
from html.parser import HTMLParser
from time import time as _wall_clock

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'skill' / 'armchair-tracer' / 'scripts'))
import check_card  # noqa: E402

UA = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 14_8) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.6 Safari/605.1.15'
SCHEMA = HERE.parent / 'skill' / 'armchair-tracer' / 'assets' / 'card.schema.json'
MAX_CARD_BYTES = 1024 * 1024
MAX_EVIDENCE_BYTES = 16 * 1024 * 1024
MAX_PAGE_BYTES = 32 * 1024 * 1024
MAX_REDIRECTS = 5
FETCH_S = 45
CHECK_S = 180                       # the whole live check, from the start of run() (monotonic clock)
CHECK_BYTES = 64 * 1024 * 1024      # bytes received over every hop plus text kept, all pages together, plus saved
                                    # evidence bytes read (not the work of decoding markup that yields no text)
MAX_FETCHES = 20                    # distinct pages fetched per check
MAX_SOURCE_ROWS = 30                # source rows (citations) checked per card; the rest are left unchecked
MAX_TEXT_BYTES = 8 * 1024 * 1024    # text extracted from one page that is matched
CHUNK = 1 << 20                     # HTML is parsed in pieces of at most this many bytes, the clock read between
BUDGET = 'check budget ran out'
NO_TEXT = 'no readable text'        # shown as "unconfirmed (no readable text)"
NO_LAYER = '[No text layer]'        # what extract-pdfs.js writes for a PDF page without text
PDF_PAGE = re.compile(r'\n\n## PDF page \d+\n\n')
USERINFO = re.compile(r'(?i)((?:\b[a-z][a-z0-9+.-]*:)?//)[^/?#\s]*@')   # up to the authority's last @; also //user@host
CHARREF = re.compile(r'&(#[0-9]+;?|#[xX][0-9a-fA-F]+;?|[^\t\n\f <&#;]{1,32};?)')   # what html.unescape decodes
SENT_FILES = ('job.json', 'prefix.txt')
NAT64 = ipaddress.ip_network('64:ff9b::/96')
EVIDENCE = re.compile(r'evidence/([^/\x00]+)')
SENTINEL = 'evidence/refused/'      # the frozen checker's probe only: never exists, never kept in any record
GAP = '[\u2026]'                    # the gap marker the host puts where greyed-out sentences leave a gap (click.GAP)
STAGE = 'pmc-pdf-'                   # prefix of the private temporary folder a fetched PDF is staged in
STALE_S = 2 * (CHECK_S + FETCH_S)    # a staging folder older than this was left by an interrupted check
STAGE_DIR = 'armchair-tracer'        # the application's own staging folder, in this user's temporary folder
STAGE_MARK = '.pmc-pdf-staging'      # the marker file the host puts in every staging folder it makes ...
STAGE_MARK_TEXT = b'armchair-tracer PDF staging folder\n'   # ... with exactly these bytes
NO_RECORD = 'the identity, passage and gap checks could not be applied: {}'
NO_STAGE = 'the PDF staging folder is not a private folder of this user'     # then no PDF is staged
NO_STAGING = 'the PDF could not be staged in the private staging folder'     # then that page is unconfirmed
NO_GAPS = ('the gap rule could not be applied: the passage sent holds "[\u2026]" but its record has no gap offsets '
           '(passage_gaps), so a gap cannot be told from a "[\u2026]" in the transcript')
BAD_GAPS = ('the gap rule could not be applied: the gap offsets of the passage sent (passage_gaps) do not each name a '
            '"[\u2026]" in it')


class _Text(HTMLParser):
    def __init__(s):
        super().__init__(); s.out = []; s.skip = 0
    def handle_starttag(s, t, a):
        s.skip += t in ('script', 'style', 'noscript')
    def handle_endtag(s, t):
        if t in ('script', 'style', 'noscript'):
            s.skip = max(0, s.skip - 1)
        if t in ('p', 'div', 'br', 'li', 'h1', 'h2', 'h3', 'tr'):
            s.out.append('\n')
    def handle_data(s, d):
        if not s.skip:
            s.out.append(d)


def host_dir(job):
    """The host-owned folder for a job's checks: a sibling of the job folder, outside anything the agent writes."""
    job = pathlib.Path(job).resolve()
    return job.parent / (job.name + '.host')


def sent_dir(job):
    """The host's record of what it sent for a job: a sibling of the job folder, written before launch."""
    job = pathlib.Path(job).resolve()
    return job.parent / (job.name + '.sent')


def record_sent(job):
    """Copy the job's job.json and prefix.txt into sent_dir(job), before anything is launched."""
    job = pathlib.Path(job).resolve()
    d = sent_dir(job)
    d.mkdir()
    for name in SENT_FILES:
        (d / name).write_bytes((job / name).read_bytes())
    return d


def sent_record(job, sent=None):
    """(the host's record of what it sent for this job, None) or (None, why it cannot be used). The record is the
    job's own sibling folder <job>.sent (sent_dir), a real folder (not a symlink); a record given that is not that
    folder is refused as ambiguous."""
    job = pathlib.Path(job).resolve()
    own = sent_dir(job)
    if sent is not None:
        given = os.path.abspath(sent)
        given = pathlib.Path(os.path.realpath(os.path.dirname(given))) / os.path.basename(given)
        if given != own:
            return None, f"the record given ({mask(str(sent))}) is not this job's own record ({own.name})"
    try:
        st = own.lstat()
    except FileNotFoundError:
        return None, f'there is no record of what the host sent ({own.name})'
    except OSError:
        return None, f'the record of what the host sent ({own.name}) cannot be read'
    if not stat.S_ISDIR(st.st_mode):
        return None, f'the record of what the host sent ({own.name}) is not a folder'
    return own, None


def needs_record(job):
    """True for a job the bridge made, whose checks need the host's record: its folder sits in a run folder that
    holds request.json, or its own job.json names a passage (a selection sent from the overlay)."""
    job = pathlib.Path(job).resolve()
    if (job.parent / 'request.json').is_file():
        return True
    raw = read_confined(job, 'job.json', MAX_CARD_BYTES)
    try:
        j = json.loads(raw.decode('utf-8')) if raw is not None else None
    except ValueError:
        j = None
    return isinstance(j, dict) and 'passage' in j


def _object(root, rel):
    """The JSON object in root/rel (read confined, at most 1 MiB, UTF-8), or None when it cannot be read as one."""
    raw = read_confined(root, rel, MAX_CARD_BYTES)
    try:
        j = json.loads(raw.decode('utf-8')) if raw is not None else None
    except ValueError:
        return None
    return j if isinstance(j, dict) else None


def record_problem(job, sent=None):
    """(the host's record of what it sent, None), or (None, why the identity, passage and gap checks cannot be
    applied), decided from the record and the run's own metadata only, before anything is replaced, read for the card
    or fetched. A job the bridge made (needs_record, or a record named) needs its record (sent_record) with a readable
    job.json naming the mark (id, mark_time, speaker_label, marked_words as text) and a readable prefix.txt; the run's
    request.json, when there is one, must be readable; a span it sent (a request that is not a mark message, or a
    passage named in the record or the job's own job.json) needs a passage that is a non-empty list of pieces with words.
    A job made outside the bridge (neither) is checked against its own copies: (its record if any, None)."""
    job = pathlib.Path(job).resolve()
    rec, why = sent_record(job, sent)
    if sent is None and not needs_record(job):
        return rec, None
    if why:
        return None, why
    meta = _object(rec, 'job.json')
    if meta is None:
        return None, f'the record of what the host sent ({rec.name}/job.json) cannot be read'
    if not all(isinstance(meta.get(k), str) for k in ('id', 'mark_time', 'speaker_label', 'marked_words')):
        return None, (f'the record of what the host sent ({rec.name}/job.json) does not name the mark '
                      '(id, mark_time, speaker_label, marked_words)')
    raw = read_confined(rec, 'prefix.txt', MAX_CARD_BYTES)
    try:
        raw = raw.decode('utf-8') if raw is not None else None
    except UnicodeDecodeError:
        raw = None
    if raw is None:
        return None, f'the record of what the host sent ({rec.name}/prefix.txt) cannot be read'
    req = None
    if os.path.lexists(job.parent / 'request.json'):
        req = _object(job.parent, 'request.json')
        if req is None:
            return None, 'the request of this run (request.json) cannot be read'
    mark = req is not None and isinstance(req.get('mark'), str) and not {'video_id', 'first', 'last'} & set(req)
    own = _object(job, 'job.json') or {}
    if 'passage' in meta or 'passage' in own or (req is not None and not mark):    # a span sent from the overlay
        pieces = meta.get('passage')
        if 'passage' not in meta:
            return None, f'the passage sent is missing from the record ({rec.name}/job.json)'
        if isinstance(pieces, list) and not pieces:
            return None, f'the passage sent is empty ({rec.name}/job.json)'
        if not (isinstance(pieces, list) and all(isinstance(p, dict) and isinstance(p.get('words'), str)
                                                 and p['words'].strip() for p in pieces)):
            return None, f'the passage sent is not a list of pieces with words ({rec.name}/job.json)'
    return rec, None


def not_vouched(job):
    """The folders the host cannot vouch for: the job folder the agent works in (its card, every evidence file it
    saved, cited, uncited or refused, and the harness logs in _harness/). Named in check.json and final.json."""
    return [pathlib.Path(job).name + '/']


class Budget:
    """One allowance for the whole live check: time until a deadline, bytes, distinct pages."""
    def __init__(self):
        self.deadline = time.monotonic() + CHECK_S
        self.bytes = CHECK_BYTES
        self.pages = MAX_FETCHES
        self.ran_out = None             # 'time', 'bytes' or 'pages' once it has run out

    def exhausted(self):
        if not self.ran_out:
            if time.monotonic() >= self.deadline:
                self.ran_out = 'time'
            elif self.bytes <= 0:
                self.ran_out = 'bytes'
            elif self.pages <= 0:
                self.ran_out = 'pages'
        return self.ran_out is not None


def read_confined(root, rel, limit):
    """Bytes of root/rel if every folder on the way is a real folder and the file a regular file (no symlink
    anywhere, no FIFO), at most `limit` bytes; otherwise None."""
    parts, fds = rel.split('/'), []
    try:
        fds.append(os.open(root, os.O_RDONLY | os.O_DIRECTORY))
        for name in parts[:-1]:
            fds.append(os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fds[-1]))
        fds.append(os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fds[-1]))
        st = os.fstat(fds[-1])
        if not stat.S_ISREG(st.st_mode) or st.st_size > limit:
            return None
        chunks, size = [], 0
        while size <= limit:
            b = os.read(fds[-1], 1 << 20)
            if not b:
                break
            chunks.append(b); size += len(b)
        return b''.join(chunks) if size <= limit else None
    except OSError:
        return None
    finally:
        for fd in fds:
            os.close(fd)


def read_within(root, rel, limit, allowance, spent=None):
    """(bytes, None) for root/rel under read_confined's rules, sized before it is opened and read only up to what
    the caller allows; otherwise (None, why): 'over' when it is larger than `limit`, 'budget' when it is within `limit`
    but larger than `allowance` (then nothing is read), 'unreadable' when it is missing, not a regular file, a symlink
    on the way, or a different file by the time it is opened. `spent` (a one-item list), if given, gains every byte
    read, also when the answer is a refusal (a file that grew while it was read)."""
    parts, fds = rel.split('/'), []
    try:
        fds.append(os.open(root, os.O_RDONLY | os.O_DIRECTORY))
        for name in parts[:-1]:
            fds.append(os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fds[-1]))
        st = os.stat(parts[-1], dir_fd=fds[-1], follow_symlinks=False)
        if not stat.S_ISREG(st.st_mode):
            return None, 'unreadable'
        if st.st_size > limit:
            return None, 'over'
        if st.st_size > allowance:
            return None, 'budget'
        fds.append(os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fds[-1]))
        now = os.fstat(fds[-1])
        if not stat.S_ISREG(now.st_mode) or (now.st_dev, now.st_ino) != (st.st_dev, st.st_ino):
            return None, 'unreadable'
        cap = min(limit, allowance)
        chunks, size = [], 0
        while size <= cap:
            b = os.read(fds[-1], min(1 << 20, cap + 1 - size))
            if not b:
                break
            chunks.append(b); size += len(b)
            if spent is not None:
                spent[0] += len(b)                       # charged as read, whatever the answer
        if size > cap:                                   # it grew while read: never past the allowance
            return None, 'over' if cap == limit else 'budget'
        return b''.join(chunks), None
    except OSError:
        return None, 'unreadable'
    finally:
        for fd in fds:
            os.close(fd)


def _jtype(v):
    return {dict: 'object', list: 'array', str: 'string', bool: 'boolean', type(None): 'null'}.get(type(v), 'number')


def _shape(v, s, where, out):
    t = s.get('type')
    if t is not None and not isinstance(v, {'object': dict, 'array': list, 'string': str}[t]):
        out.append(f'{where}: expected {t}, got {_jtype(v)}')
        return
    if 'enum' in s and v not in s['enum']:
        out.append(f"{where}: {mask(json.dumps(v, ensure_ascii=False))[:60]} is not one of: {', '.join(s['enum'])}")
    if isinstance(v, dict):
        out += [f'{where}: missing {k}' for k in s.get('required', []) if k not in v]
        for k, sub in s.get('properties', {}).items():
            if k in v:
                _shape(v[k], sub, f'{where}.{k}', out)
    if isinstance(v, list):
        if 'maxItems' in s and len(v) > s['maxItems']:
            out.append(f"{where}: more than {s['maxItems']} items")
        for i, x in enumerate(v if 'items' in s else []):
            _shape(x, s['items'], f'{where}[{i}]', out)
    if isinstance(v, str):
        if len(v) < s.get('minLength', 0):
            out.append(f"{where}: shorter than {s['minLength']} character(s)")
        elif 'pattern' in s and re.search(s['pattern'], v) is None:
            out.append(f"{where}: does not match {s['pattern']}")


def shape_problems(card):
    """Where a card breaks the new-job shape: the skill's card schema as the host ships it (types, required keys,
    allowed values, item counts, non-blank statement). Null is never an object, an array or a string."""
    out = []
    _shape(card, json.loads(SCHEMA.read_text()), 'card', out)
    return out


def _evidence(job, s, budget):
    """(None, its bytes) if the source's evidence file passes the source rules, else (why not, None); (BUDGET, None)
    if it passes them but is larger than what the budget has left (then it is not read). Every byte read is
    charged to the budget here, also for a file that is then refused (wrong first line). The caller copies it."""
    ef, url = s.get('evidence_file'), s.get('url')
    m = EVIDENCE.fullmatch(ef) if isinstance(ef, str) else None
    if not m or m.group(1) in ('.', '..'):
        return f'evidence_file {ef!r} must name a file directly inside out/evidence/', None
    spent = [0]
    data, why = read_within(job, 'out/' + ef, MAX_EVIDENCE_BYTES, max(budget.bytes, 0), spent)
    budget.bytes -= spent[0]                         # a refused read never leaves the allowance unchanged
    if why == 'budget':
        return BUDGET, None
    if data is None:
        return (f'{ef} is not a regular file inside out/evidence/ (missing, a symlink, or over {MAX_EVIDENCE_BYTES} '
                'bytes)'), None
    if not isinstance(url, str) or data.split(b'\n', 1)[0].decode('utf-8', 'replace').strip() != url:
        return FIRST_LINE.format(ef), None
    return None, data


FIRST_LINE = 'the first line of {} is not exactly the cited URL'


def _page_body(data):
    """A saved evidence file's text without its first line (the cited URL, the file's provenance): a passage
    counts as saved only if the page's own text holds it."""
    parts = data.split(b'\n', 1)
    return parts[1].decode('utf-8', 'replace') if len(parts) > 1 else ''


def _hidden(text):
    """The spans (start, end) of `text` that hold URL user information once its HTML character references are
    decoded (html.unescape's rules, one reference at a time), each from just after '//' to the end of its '@', in the
    text as written. Nothing is decoded in the text itself: the decoded view only says where the user information is."""
    segs, out, pos, n = [], [], 0, 0        # segs: (start in the decoded view, start, end in text, a reference)
    for m in CHARREF.finditer(text):
        if m.start() > pos:
            segs.append((n, pos, m.start(), False)); out.append(text[pos:m.start()]); n += m.start() - pos
        r = html.unescape(m.group(0))
        if r:
            segs.append((n, m.start(), m.end(), True)); out.append(r); n += len(r)
        pos = m.end()
    if pos < len(text):
        segs.append((n, pos, len(text), False)); out.append(text[pos:])
    starts = [s[0] for s in segs]

    def at(i, end):
        a, s, e, ref = segs[bisect_right(starts, i) - 1]
        return (e if end else s) if ref else s + i - a + (1 if end else 0)
    return [(at(m.end(1), False), at(m.end() - 1, True)) for m in USERINFO.finditer(''.join(out))]


def mask(text):
    """Text with the user information of every URL in it replaced by ***, for every record and message;
    scheme-relative references (//user@host) too. Also where HTML character references hide it (&#64; for @):
    only the user information is replaced, in place; every other character, encoded or not, stays as it was. One
    masker for everything the host keeps, stores or returns."""
    if not isinstance(text, str):
        return text
    text = USERINFO.sub(r'\1***@', text)
    if '&' not in text:
        return text
    out, pos = [], 0
    for a, b in _hidden(text):
        out += [text[pos:a], '***@']; pos = b
    return ''.join(out) + text[pos:]


def mask_bytes(data):
    """A file's bytes with mask() applied to its text (bytes that are not UTF-8 are kept as they are). The
    file is never decoded as a whole: only the user information is replaced, so a page's first (URL) line and its
    other characters stay byte-for-byte."""
    return mask(data.decode('utf-8', 'surrogateescape')).encode('utf-8', 'surrogateescape')


def _held(seen, rel, data):
    """Note `rel` (a path in the agent's folder) as an unmasked original if the bytes the check has just read hold
    user information; the host never reads a file again only to label it. Returns the masked bytes."""
    out = mask_bytes(data)
    if out != data and ('job/' + rel) not in seen:
        seen.append('job/' + rel)
    return out


def masked(obj):
    """A JSON value with mask() applied to every string in it (keys included)."""
    if isinstance(obj, str):
        return mask(obj)
    if isinstance(obj, list):
        return [masked(x) for x in obj]
    if isinstance(obj, dict):
        return {mask(k): masked(v) for k, v in obj.items()}
    return obj


# everything that is not ordinary globally reachable unicast, from the IANA IPv4 and IPv6 special-purpose address
# registries (plus multicast and the reserved 240/4); judged by this table, never by the interpreter's is_global.
SPECIAL_V4 = tuple(ipaddress.ip_network(n) for n in (
    '0.0.0.0/8', '10.0.0.0/8', '100.64.0.0/10', '127.0.0.0/8', '169.254.0.0/16', '172.16.0.0/12', '192.0.0.0/24',
    '192.0.2.0/24', '192.31.196.0/24', '192.52.193.0/24', '192.88.99.0/24', '192.168.0.0/16', '192.175.48.0/24',
    '198.18.0.0/15', '198.51.100.0/24', '203.0.113.0/24', '224.0.0.0/4', '240.0.0.0/4'))
GLOBAL_V6 = ipaddress.ip_network('2000::/3')        # IPv6 global unicast; everything outside it is refused
SPECIAL_V6 = tuple(ipaddress.ip_network(n) for n in (
    '2001::/23', '2001:db8::/32', '2002::/16', '2620:4f:8000::/48', '3fff::/20', '5f00::/16'))
MAPPED = ipaddress.ip_network('::ffff:0:0/96')


def public_address(ip):
    """True only for an ordinary globally reachable unicast address: IPv4 outside SPECIAL_V4; IPv6 inside
    2000::/3 and outside SPECIAL_V6 (Teredo, 6to4, ORCHID, documentation, AS112 ...); IPv4-mapped and NAT64
    (64:ff9b::/96) addresses are judged as the IPv4 address they carry. A zone (%) is refused. The offline tests
    replace this function in-process; no message or file can."""
    if '%' in str(ip):
        return False
    try:
        a = ipaddress.ip_address(str(ip))
    except ValueError:
        return False
    if a.version == 6:
        if a in MAPPED:
            a = a.ipv4_mapped
        elif a in NAT64:
            a = ipaddress.IPv4Address(int(a) & 0xFFFFFFFF)
        else:
            return a in GLOBAL_V6 and not any(a in n for n in SPECIAL_V6)
    return not any(a in n for n in SPECIAL_V4)


def addresses(host, port):
    """Every address the system resolver gives for host. The offline tests replace this function in-process."""
    return list(dict.fromkeys(ai[4][0] for ai in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)))


AUTHORITY = re.compile(r'(\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9.-]+)(?::([0-9]*))?')
LABEL = re.compile(r'(?!-)[A-Za-z0-9-]{1,63}(?<!-)')
NUMERIC = re.compile(r'(?i)[0-9]+|0x[0-9a-f]*')     # a last label like this makes curl read the host as IPv4


def _target(url):
    """((host, port, literal), None) for a URL the host may fetch, else (None, why). One strictly parsed authority
    gives the host checked, the address pinned and the URL curl gets (the URL itself, whose authority is then exactly
    this host and port). why is 'scheme', 'credentials' or the authority rule that failed."""
    if not isinstance(url, str) or re.search(r'[\x00-\x20\x7f\\]', url):
        return None, ('scheme' if not isinstance(url, str) else 'spaces, control characters or a backslash in the URL')
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return None, 'scheme'
    if parts.scheme not in ('http', 'https') or not parts.netloc:
        return None, 'scheme'
    if '@' in parts.netloc:
        return None, 'credentials'
    m = AUTHORITY.fullmatch(parts.netloc)
    if not m:
        return None, 'a host name or address that is not supported'
    host, port = m.group(1), m.group(2)
    if port is not None:
        if port == '':
            return None, 'an empty port'
        if not re.fullmatch(r'[1-9][0-9]{0,4}', port) or int(port) > 65535:
            return None, f'port {port} (a port is a number from 1 to 65535 without leading zeros)'
    port = int(port) if port else (443 if parts.scheme == 'https' else 80)
    if host.startswith('['):
        try:
            ipaddress.IPv6Address(host[1:-1])
        except ValueError:
            return None, 'an IPv6 address that is not supported'
        return (host[1:-1].lower(), port, True), None
    labels = host.split('.')
    if len(host) > 253 or not all(LABEL.fullmatch(x) for x in labels):
        return None, 'a host name that is not supported'
    if NUMERIC.fullmatch(labels[-1]):
        try:
            ok = str(ipaddress.IPv4Address(host)) == host
        except ValueError:
            ok = False
        if not ok:
            return None, 'an IPv4 address not written as four plain decimal numbers'
        return (host, port, True), None
    return (host.lower(), port, False), None


def _refused(url, here, why):
    """The problem text for a URL (or, after a redirect, its target) that breaks a source rule; URLs masked."""
    if why == 'scheme':
        return f'{mask(url)!r} is not an http(s) URL' if here == url else f'{mask(url)} redirects to a URL that is not http(s)'
    if why == 'credentials':
        return (f'{mask(url)} has a user name or password in it' if here == url else
                f'{mask(url)} redirects to {mask(here)}, which has a user name or password in it')
    return (f'{mask(url)} is not a supported web address ({why})' if here == url else
            f'{mask(url)} redirects to {mask(here)}, which is not a supported web address ({why})')


def _lookup(host, port, seconds):
    """(addresses, None) or ([], why): addresses() run in a helper thread that is given up after `seconds`; why
    is 'time' when the lookup did not finish in time."""
    box = {}

    def run():
        try:
            box['ips'] = list(addresses(host, port))
        except Exception as e:                 # resolver errors: no address
            box['err'] = type(e).__name__
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(max(seconds, 0.0))
    if t.is_alive():
        return [], 'time'
    if box.get('ips'):
        return box['ips'], None
    return [], box.get('err', 'no address')


def _time_up(budget, page_end):
    """The reason when time has run out for this page: the budget's when the budget's deadline came first (then the
    budget is marked as run out), else the page's own limit, which is that page's reason only."""
    if budget.deadline <= page_end:
        budget.ran_out = budget.ran_out or 'time'
        return BUDGET
    return f'timed out after {FETCH_S} s'


def _late(budget, page_end):
    """None while both the page and the budget have time left; otherwise the reason (_time_up)."""
    return _time_up(budget, page_end) if time.monotonic() >= min(page_end, budget.deadline) else None


def _with_status(code, reason):
    """A timeout or budget reason for a transfer that had already given an HTTP error status keeps that status."""
    return f'HTTP {code}; {reason}' if code[0] in '45' else reason


def _html_text(body, budget, page_end, used=None):
    """(text, None) or (None, reason): the readable text of an HTML page, parsed in pieces with the clock read between
    them. The text is charged to the budget's bytes as it is produced, and nothing is kept once the budget is
    gone. Each piece is cut in bytes (whole characters only), never larger than what the budget has left, so the
    text made from it cannot pass the allowance. Only that piece is decoded, never the rest of the body; `used` (a
    one-item list), if given, holds how many bytes of the body were decoded. Only the text produced is charged, so
    markup that yields no text (tags, comments) is decoded without being charged: the allowance caps the text kept,
    not the decoding work."""
    t, data, i, seen, n = _Text(), memoryview(body), 0, 0, 0
    while i < len(data):
        if budget.bytes <= 0:
            budget.ran_out = budget.ran_out or 'bytes'
            return None, BUDGET
        step, back = min(CHUNK, budget.bytes, len(data) - i), 0
        while step and back < 3 and i + step < len(data) and data[i + step] & 0xC0 == 0x80:   # back to a character's start
            step -= 1; back += 1
        if not step:                                     # the next character is larger than what is left
            budget.ran_out = budget.ran_out or 'bytes'
            return None, BUDGET
        t.feed(bytes(data[i:i + step]).decode('utf-8', 'replace'))
        i += step
        if used is not None:
            used[0] = i
        made = sum(len(x.encode('utf-8', 'replace')) for x in t.out[seen:])
        n, seen = n + made, len(t.out)
        budget.bytes -= made
        if budget.bytes < 0:
            budget.ran_out = budget.ran_out or 'bytes'
            return None, BUDGET
        late = _late(budget, page_end)
        if late:
            return None, late
        if n > MAX_TEXT_BYTES:
            return None, f'the page text is over {MAX_TEXT_BYTES} bytes'
    text = html.unescape(''.join(t.out))
    budget.bytes -= max(0, len(text.encode('utf-8', 'replace')) - n)     # what unescaping added, if anything
    if budget.bytes < 0:
        budget.ran_out = budget.ran_out or 'bytes'
        return None, BUDGET
    return text, None


def _hop(url, host, port, ip, seconds, cap, literal=False):
    """One request, no redirect followed, connected to the checked address: (rc, status, redirect URL, body, over).
    host and port are the URL's own validated authority, so the pin is the address curl connects to."""
    cmd = ['curl', '-q', '-s', '--globoff', '--noproxy', '*', '--proto', '=http,https']
    if not literal:
        cmd += ['--resolve', f"{host}:{port}:{'[' + ip + ']' if ':' in ip else ip}"]
    cmd += ['--max-time', f'{seconds:.3f}', '--max-filesize', str(cap), '-A', UA, '-o', '-',
            '-w', '%{stderr}%{http_code} %{redirect_url}', '--url', url]
    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    guard = threading.Timer(seconds + 1, p.kill)          # curl's own --max-time, plus 1 s
    guard.start()
    body, over = bytearray(), False
    try:
        while True:
            chunk = p.stdout.read(1 << 16)
            if not chunk:
                break
            body += chunk
            if len(body) > cap:
                over = True
                p.kill()
                break
        err = p.communicate()[1].decode('utf-8', 'replace').strip()
    finally:
        guard.cancel()
    code, _, nxt = err.partition(' ')
    return p.returncode, code if re.fullmatch(r'[0-9]{3}', code) else '000', nxt.strip(), bytes(body), over


def fetch(url, cache, budget=None):
    """(http code, page text, redirects, problem, reason). A broken source rule is a problem; a page that cannot be
    read (error status, no readable text, too slow, too many redirects, failed lookup or transfer, budget gone) is
    unconfirmed with the reason; neither is ever a found page. Text with a reason is readable text with a note (some
    PDF pages had no text layer). Redirects are followed here, one checked hop at a time. Every step runs
    against the page's 45 s and the budget."""
    budget = budget or Budget()
    where, why = _target(url)
    if why:
        return '0', '', 0, _refused(url, url, why), None
    cache.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha1(url.encode()).hexdigest()[:10]
    page_end = time.monotonic() + FETCH_S
    here, redirects, code = url, 0, '000'
    while True:
        host, port, literal = where
        late = _late(budget, page_end)
        if late:
            return code, '', redirects, None, late
        if literal:
            ips = [host]
        else:
            ips, err = _lookup(host, port, min(page_end, budget.deadline) - time.monotonic())
            if err == 'time':
                return code, '', redirects, None, _time_up(budget, page_end)
            if not ips:
                return code, '', redirects, None, f'name lookup failed ({err})'
        bad = [ip for ip in ips if not public_address(ip)]
        if bad:
            return code, '', redirects, (f'{mask(url)} is not a public web address ({bad[0]})' if here == url else
                                         f'{mask(url)} redirects to {mask(here)}, which is not a public web address '
                                         f'({bad[0]})'), None
        end = min(page_end, budget.deadline)
        seconds, cap = end - time.monotonic(), min(MAX_PAGE_BYTES, budget.bytes)
        if cap <= 0:
            budget.ran_out = budget.ran_out or 'bytes'
            return code, '', redirects, None, BUDGET
        if seconds <= 0:
            return code, '', redirects, None, _time_up(budget, page_end)
        rc, code, nxt, body, over = _hop(here, host, port, ips[0], seconds, cap, literal)
        budget.bytes -= len(body)
        if over or rc == 63:
            if cap < MAX_PAGE_BYTES:
                budget.ran_out = budget.ran_out or 'bytes'
                return code, '', redirects, None, _with_status(code, BUDGET)
            return code, '', redirects, f'{mask(url)} sends more than {MAX_PAGE_BYTES} bytes', None
        if rc in (28, -9):                # a status already received is kept with the reason
            return code, '', redirects, None, _with_status(code, _time_up(budget, page_end))
        if rc != 0:                       # an error status survives a transfer that broke off
            return code, '', redirects, None, (f'HTTP {code}' if code[0] in '45' else f'transfer failed (curl exit {rc})')
        if code[0] == '3' and nxt:
            if redirects == MAX_REDIRECTS:
                return code, '', redirects, None, f'more than {MAX_REDIRECTS} redirects'
            redirects += 1
            here = nxt
            where, why = _target(here)
            if why:
                return code, '', redirects, _refused(url, here, why), None
            continue
        break
    if code[0] != '2':                    # the status decides before any text is read
        return code, '', redirects, None, f'HTTP {code}'
    if not body:
        return code, '', redirects, None, NO_TEXT
    note = None
    if body[:5] == b'%PDF-':
        text, why, note = _pdf_text(body, budget, page_end)    # staged outside the job's folders
        if why:
            return code, '', redirects, None, why
    else:
        used = [0]
        text, why = _html_text(body, budget, page_end, used)    # charged as produced, kept only if it fits
        if used[0] == len(body):                                # a page decoded whole is masked whole; one
            (cache / f'{h}.raw').write_bytes(mask_bytes(body))  # cut short by the budget keeps no copy (masked)
        if why:
            return code, '', redirects, None, why
    size = len(text.encode('utf-8', 'replace'))
    if size > MAX_TEXT_BYTES:
        return code, '', redirects, None, f'the page text is over {MAX_TEXT_BYTES} bytes'
    (cache / f'{h}.txt').write_text(mask(text))                 # masked; the match runs on the text in memory
    if not re.search(r'\w', text):
        return code, '', redirects, None, NO_TEXT
    return code, text, redirects, None, note


def _stopped(out):
    """True if the PDF helper's report (its JSON on stdout) says it stopped at the limit it was given."""
    try:
        rows = json.loads(out or '[]')
    except ValueError:
        return False
    return isinstance(rows, list) and any(isinstance(r, dict) and r.get('stopped') is True for r in rows)


def _pdf_text(body, budget, page_end):
    """(text, None, note) or (None, reason, None) for a PDF page. The helper is given the allowance left (at most
    MAX_TEXT_BYTES) and stops there; what it wrote is sized before it is read and read only up to the allowance, then
    charged. The PDF and the helper's unmasked text are staged in a private temporary folder (mode 0700, outside
    the job folder and <job>.host), which is removed when this page is done, whether the helper finished, failed or was
    interrupted; _sweep_stage removes any folder an interrupted check left behind (the caller keeps the masked text)."""
    late = _late(budget, page_end)
    if late:
        return None, late, None
    limit = min(MAX_TEXT_BYTES, budget.bytes)
    if limit <= 0:
        budget.ran_out = budget.ran_out or 'bytes'
        return None, BUDGET, None
    over = f'the page text is over {MAX_TEXT_BYTES} bytes'
    root = _stage_root()
    if root is None:                                  # never staged anywhere else
        return None, NO_STAGE, None
    try:
        stage = pathlib.Path(tempfile.mkdtemp(prefix=STAGE, dir=root))
    except OSError as e:                              # this page is unconfirmed, the card goes on
        return None, f'{NO_STAGING} ({type(e).__name__})', None
    try:
        try:
            (stage / STAGE_MARK).write_bytes(STAGE_MARK_TEXT)     # the host's marker, before anything else
            pdf, ft = stage / 'page.pdf', stage / 'page.full.txt'
            pdf.write_bytes(body)
        except OSError as e:                          # as above; the finally below removes what was made
            return None, f'{NO_STAGING} ({type(e).__name__})', None
        try:
            helper = subprocess.run(['osascript', '-l', 'JavaScript', str(HERE / 'extract-pdfs.js'), f'--limit={limit}',
                                     str(pdf)], capture_output=True, text=True,
                                    timeout=max(min(page_end, budget.deadline) - time.monotonic(), 0.001))
        except subprocess.TimeoutExpired:
            return None, _time_up(budget, page_end), None
        if helper.returncode != 0:            # a failing helper is not a page without text
            return None, f'the PDF text helper failed (exit {helper.returncode})', None
        if _stopped(helper.stdout):           # it stopped at the limit it was given
            if limit < MAX_TEXT_BYTES:
                budget.ran_out = budget.ran_out or 'bytes'
                return None, BUDGET, None
            return None, over, None
        spent = [0]
        data, why = (b'', None) if not ft.exists() else read_within(stage, ft.name, MAX_TEXT_BYTES, budget.bytes, spent)
        budget.bytes -= spent[0]              # what was read is charged, whatever the answer
        if why == 'budget':                   # sized before it is read; nothing past the allowance is read
            budget.ran_out = budget.ran_out or 'bytes'
            return None, BUDGET, None
        if why:
            return None, over, None
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    parts = PDF_PAGE.split(data.decode('utf-8', 'replace')) if data else ['']
    pages = parts[1:] if not parts[0].strip() else parts                # the helper starts with a page heading
    blank = sum(p.strip() == NO_LAYER for p in pages)
    text = '\n'.join(p for p in pages if p.strip() != NO_LAYER)
    note = f'{NO_TEXT} on {blank} of {len(pages)} PDF pages' if blank and len(pages) > blank else None
    return text, None, note


def _match(passage, tn, tns):
    """(live, spacing_insensitive) for a passage on a page text normalised once (tn = check_card.norm(text), tns = tn
    without spaces): check_card.in_text first; if that fails, every '...'-separated piece in order ignoring spaces
    (PDF text layers often drop them: "leastAugust2019asaresult"). Matching a row is a search, not a new pass."""
    parts = [check_card.norm(q) for q in re.split(r'\.\.\.|…', passage or '')]
    parts, pos = [q for q in parts if q], 0
    for q in parts:
        i = tn.find(q, pos)
        if i < 0:
            break
        pos = i + len(q)
    else:
        if parts:
            return True, False
    pos = 0
    for q in [x.replace(' ', '') for x in parts]:
        if not q:
            continue
        i = tns.find(q, pos)
        if i < 0:
            return False, False
        pos = i + len(q)
    return pos > 0, pos > 0


def in_words(q, text):
    """check_card.in_text with whole words: each '...'-separated piece of q, normalised as check_card does, must
    appear in order in the normalised text, starting and ending at word boundaries ("we" is not in "showed")."""
    parts = [check_card.norm(p) for p in re.split(r'\.\.\.|…', q or '')]
    parts = [p for p in parts if p]
    if not parts:
        return False
    t, pos = check_card.norm(text), 0
    for p in parts:
        m = re.compile(('(?<!\\w)' if re.match(r'\w', p) else '') + re.escape(p)
                       + ('(?!\\w)' if re.search(r'\w$', p) else '')).search(t, pos)
        if not m:
            return False
        pos = m.end()
    return True


def gap_record(sent):
    """({piece: [offsets]}, None), the gap markers the host recorded in the passage sent (job.json passage_gaps:
    [piece, character offset] of each), or (None, why) when the record cannot tell a gap from a "[…]" said in the
    transcript: the passage holds "[…]" but the record has no passage_gaps (a folder made before v0.6a.4 records them
    only when there is a gap), or an entry is not a [piece, offset] pair naming a "[…]" of the passage."""
    pieces = sent.get('passage') if isinstance(sent, dict) else None
    words = [p.get('words') if isinstance(p, dict) and isinstance(p.get('words'), str) else '' for p in
             (pieces if isinstance(pieces, list) else [])]
    if not isinstance(sent, dict) or 'passage_gaps' not in sent:
        return (None, NO_GAPS) if any(GAP in w for w in words) else ({}, None)
    gaps, cuts = sent['passage_gaps'], {}
    if not isinstance(gaps, list):
        return None, BAD_GAPS
    for g in gaps:
        if not (isinstance(g, list) and len(g) == 2 and all(type(x) is int for x in g) and 0 <= g[0] < len(words)
                and g[1] >= 0 and words[g[0]][g[1]:g[1] + len(GAP)] == GAP and g[1] not in cuts.get(g[0], [])):
            return None, BAD_GAPS
        cuts.setdefault(g[0], []).append(g[1])
    return cuts, None


def stretches(sent):
    """The passage sent as its unbroken stretches: each piece's words, cut at the gap markers the host itself put
    there (gap_record); a "[…]" the transcript itself holds is text, not a gap. A record whose gaps cannot be
    told (gap_record) has no stretches."""
    pieces = sent.get('passage') if isinstance(sent, dict) else None
    cuts, bad = gap_record(sent)
    if bad:
        return []
    out = []
    for i, p in enumerate(pieces if isinstance(pieces, list) else []):
        w = p.get('words') if isinstance(p, dict) else None
        if not isinstance(w, str):
            continue
        pos = 0
        for off in sorted(cuts.get(i, [])):
            if off >= pos:
                out.append(w[pos:off]); pos = off + len(GAP)
        out.append(w[pos:])
    return [x.strip() for x in out if x.strip()]


def passage_problems(card, sent, heard):
    """For a job whose record lists the selected passage, each claim's transcript quote must lie in one of the
    selected pieces (earlier prefix lines may still be cited as what prompted it). One problem per claim whose quote
    is in the transcript (heard[i] true; check_card already reports a quote that is not) but outside the passage.
    Matched as whole words (in_words); a greyed-out sentence is not in the passage. The quote must lie in
    one unbroken stretch (stretches()); a quote found only by joining the two sides of a gap fails as joined text.
    When the gap rule cannot be applied (gap_record), that is a problem of its own: the card never passes on a
    record whose gaps cannot be told. Every quote is masked before it is shortened."""
    pieces = sent.get('passage') if isinstance(sent, dict) else None
    if not isinstance(pieces, list) or not pieces:
        return []
    texts = [p.get('words') for p in pieces if isinstance(p, dict) and isinstance(p.get('words'), str)]
    _, bad = gap_record(sent)
    runs = stretches(sent)
    out = [bad] if bad and any(heard) else []
    for ci, (c, found) in enumerate(zip(card.get('testable_claims') or [], heard), 1):
        q = c.get('transcript_quote') if isinstance(c, dict) else None
        if found and not (isinstance(q, str) and any(in_words(q, t) for t in (texts if bad else runs))):
            if not bad and isinstance(q, str) and any(in_words(q, t) for t in texts):
                out.append(f'claim {ci}: transcript_quote joins text across a gap ({GAP}) in the passage sent: '
                           f'{mask(str(q))[:70]!r}')
            else:
                out.append(f'claim {ci}: transcript_quote is not in the passage sent: {mask(str(q))[:70]!r}')
    return out


def caption_problems(card, sent):
    """For a job made from captions (job.json "captions"): a claim quote or the attribution evidence that is
    in no single piece of the passage but is found by joining pieces fails as joined across a stretch not heard (each
    caption piece is one heard stretch: a quote never bridges a skip, with or without an ellipsis). Its speaker fields
    are rule 6 of check_card.check (the card agent's self-check and this final check apply one rule, here on
    the host's own record of the job). Nothing for any other job."""
    cap = sent.get('captions') if isinstance(sent, dict) else None
    if not isinstance(cap, dict):
        return []
    pieces = [p['words'] for p in sent.get('passage') or [] if isinstance(p, dict) and isinstance(p.get('words'), str)]
    skips = [x.get('text') for x in cap.get('passage_skips') or [] if isinstance(x, dict) and isinstance(x.get('text'), str)]
    out = []
    at = card.get('attribution') if isinstance(card.get('attribution'), dict) else {}
    quotes = [(f'claim {i}', c.get('transcript_quote')) for i, c in enumerate(card.get('testable_claims') or [], 1)
              if isinstance(c, dict)] + [('attribution', at.get('evidence_words'))]
    for where, q in quotes:
        if isinstance(q, str) and q.strip() and len(pieces) > 1 and not any(in_words(q, t) for t in pieces) \
                and in_words(q, ' '.join(pieces)):
            out.append(f'{where}: quote joins text across a stretch not heard ({"; ".join(skips) or "a caption gap"}): '
                       f'{mask(q)[:70]!r}')
    return out


def record_cleanup(job, result):
    """The clean-up result, written once into the job folder (cleanup.json, the card agent's reading aid)
    and into the host's record beside it, before the card harness starts; job.json and prefix.txt are not changed."""
    job = pathlib.Path(job).resolve()
    data = json.dumps(masked(result), ensure_ascii=False, indent=1).encode('utf-8')
    for d in (job, sent_dir(job)):
        (d / 'cleanup.json').write_bytes(data)


def gap_rule(card, sent):
    """What the gap rule did for a card checked against a record with a passage: "applied", "nothing to check:
    the card has no claims", or why it could not be applied (gap_record); None when the record has no passage."""
    pieces = sent.get('passage') if isinstance(sent, dict) else None
    if not isinstance(pieces, list) or not pieces:
        return None
    if not card.get('testable_claims'):
        return 'nothing to check: the card has no claims'
    _, bad = gap_record(sent)
    return bad or 'applied'


def raw_quote_problems(card, prefix, captions=False):
    """Masking never makes a quote match. A transcript quote that mask() would change holds user information; it is
    checked as written against the transcript as sent (a transcript sent by the overlay is masked at its source).
    Found where check_card finds a quote (check_card.runs, places), so a caption quote may run over block
    lines of one heard stretch here too."""
    found = check_card.runs(prefix, captions)
    pb, at = card.get('prompted_by') or {}, card.get('attribution') or {}
    quotes = [('prompted_by', sp.get('quote')) for sp in pb.get('spans') or [] if isinstance(sp, dict)]
    quotes += [('attribution', at.get('evidence_words'))]
    quotes += [(f'claim {i}', c.get('transcript_quote')) for i, c in enumerate(card.get('testable_claims') or [], 1)
               if isinstance(c, dict)]
    return [f'{where}: quote holds user information the transcript sent does not: {mask(q)[:70]!r}'
            for where, q in quotes
            if isinstance(q, str) and mask(q) != q and not check_card.places(q, found)]


def identity_problems(card, sent):
    """Which of the card's id, mark time, voice and marked words differ from the job the host sent."""
    ends = lambda x: check_card.norm(x if isinstance(x, str) else '').strip(' .,-')
    out = [k for k in ('id', 'mark_time') if card.get(k) != sent.get(k)]
    if str(card.get('speaker_label', '')).strip('«»* ') != sent.get('speaker_label'):
        out.append('speaker_label')
    if ends(card.get('marked_words')) != ends(sent.get('marked_words')):
        out.append('marked_words')
    return out


def _saved_row(c, s, k, saved, refused, unchecked):
    """The check record's row for source k: the card's own evidence file name and one result, reconciled with the
    host's own check. saved_check is "found" or "not found" (matched on the saved page's body), "refused" (with the
    source rule it broke: a file missing, not regular or too large has file_ok false; a wrong first line has
    url_matches_file false) or "not checked (check budget ran out)" (nothing about the file is known: file_ok,
    url_matches_file and passage_in_saved are null). Texts are masked before they are shortened."""
    row = {'claim': mask(str(c.get('claim', '')))[:60], 'url': mask(s.get('url')),
           'evidence_file': mask(s.get('evidence_file')), 'passage': mask(str(s.get('passage') or ''))[:120],
           'verdict': c.get('verdict')}
    if k in unchecked:
        return dict(row, file_ok=None, url_matches_file=None, passage_in_saved=None, saved_check=f'not checked ({BUDGET})')
    if k in refused:
        first = refused[k] == FIRST_LINE.format(s.get('evidence_file'))
        return dict(row, file_ok=first, url_matches_file=False if first else None, passage_in_saved=None,
                    saved_check='refused', problem=refused[k])
    return dict(row, file_ok=True, url_matches_file=True, passage_in_saved=saved[k],
                saved_check='found' if saved[k] else 'not found')


def _check(job, host, sent=None, budget=None, seen=None):
    seen = [] if seen is None else seen
    snap = host / 'check'
    (snap / 'out' / 'evidence').mkdir(parents=True)
    raw = read_confined(job, 'out/card.json', MAX_CARD_BYTES)
    if raw is None:
        return {'card': False, 'reason': 'missing card', 'fails': []}
    _held(seen, 'out/card.json', raw)                # labelled from the bytes just read
    try:
        card = json.loads(raw.decode('utf-8'))
    except Exception:
        card = None
    if not isinstance(card, dict):
        return {'card': False, 'reason': 'invalid card: out/card.json is not a JSON object', 'fails': []}
    try:
        json.dumps(card, ensure_ascii=False).encode('utf-8')
    except UnicodeEncodeError:
        return {'card': False, 'reason': 'invalid card: text that cannot be sent as UTF-8', 'fails': []}
    problems = shape_problems(card)
    if problems:
        return {'card': False, 'reason': f'invalid card: {len(problems)} problem(s)', 'fails': problems}
    changed = []
    for name in SENT_FILES:
        data = read_confined(job, name, MAX_CARD_BYTES)
        if sent is not None:                         # the host's record decides, before any fetch
            mine = read_confined(sent, name, MAX_CARD_BYTES)
            if mine is None:
                return {'card': False, 'reason': f'no record of what the host sent ({name})', 'fails': []}
            changed += [name] if data != mine else []
            data = mine
        if data is None:
            return {'card': False, 'reason': f'invalid job: {name} is not a regular file', 'fails': []}
        (snap / name).write_bytes(data)
    if changed:
        return {'card': False, 'reason': f"the job folder's {' and '.join(changed)} "
                                         f"{'differ' if len(changed) > 1 else 'differs'} from what the host sent", 'fails': []}
    if sent is not None:
        wrong = identity_problems(card, json.loads((snap / 'job.json').read_bytes()))
        if wrong:
            return {'card': False, 'reason': f"the card does not match the mark the host sent: {', '.join(wrong)}",
                    'fails': []}
    budget = budget or Budget()
    flat = [(ci, si, s) for ci, c in enumerate(card['testable_claims'], 1) for si, s in enumerate(c['sources'], 1)]
    shown = masked(card)                             # the host's copy, masked as a whole, with its own file names
    probe = json.loads(json.dumps(shown))            # the frozen checker matches no saved passage on masked text
    for k, (ci, si, _) in enumerate(flat):
        probe['testable_claims'][ci - 1]['sources'][si - 1]['evidence_file'] = f'{SENTINEL}{k}'
    (snap / 'out' / 'card.json').write_text(json.dumps(probe, ensure_ascii=False))
    _, frozen = check_card.check(snap)               # the transcript quotes; its placeholder rows are replaced below
    (snap / 'out' / 'card.json').write_text(json.dumps(shown, ensure_ascii=False))
    sentinel = {f'evidence file missing: {SENTINEL}{k}' for k in range(len(flat))}
    rep = check_card.check.report
    refused, rules, unchecked, saved, missing, withheld = {}, [], set(), [False] * len(flat), [], []
    for k, (ci, si, s) in enumerate(flat):           # one row at a time: read, check, keep the result, release
        if k >= MAX_SOURCE_ROWS or budget.exhausted():   # past the cap or the budget: never read or matched
            unchecked.add(k)
            continue
        why, data = _evidence(job, s, budget)        # never read past the allowance; every byte read charged
        if time.monotonic() >= budget.deadline:      # a read that ends past the deadline decides nothing, whatever
            budget.ran_out = budget.ran_out or 'time'    # it found (its bytes stay charged): not checked in time
            unchecked.add(k)
            continue
        if why == BUDGET:
            budget.ran_out = budget.ran_out or 'bytes'
            unchecked.add(k)
            continue
        if why:
            refused[k] = why
            rules.append(f'source rule: claim {ci} source {si}: {why}')
            continue
        kept = _held(seen, 'out/' + s['evidence_file'], data)
        (snap / 'out' / s['evidence_file']).write_bytes(kept)    # masked
        if time.monotonic() >= budget.deadline:      # a read that ends past the allowance checks nothing
            budget.ran_out = budget.ran_out or 'time'
            unchecked.add(k)
            continue
        ok = check_card.in_text(s.get('passage', ''), _page_body(data))   # unmasked, in memory; the body only
        if ok and kept != data and not check_card.in_text(mask(s.get('passage') or ''), _page_body(kept)):
            (snap / 'out' / s['evidence_file']).unlink()    # a kept copy never contradicts the result recorded
            withheld.append('job/out/' + s['evidence_file'])
        data = kept = None                           # released before the next row is read
        if time.monotonic() >= budget.deadline:      # a row that ends past the allowance validates nothing
            budget.ran_out = budget.ran_out or 'time'
            unchecked.add(k)
            continue
        saved[k] = ok
        if not ok:
            missing.append(f"passage not in {s['evidence_file']}: {mask(s.get('passage') or '')[:60]!r}")
    fails = rules + [f for f in frozen if f not in sentinel] + missing
    rep['sources'] = [_saved_row(card['testable_claims'][ci - 1], s, k, saved, refused, unchecked)
                      for k, (ci, si, s) in enumerate(flat)]   # one reconciled row per source, its real file name
    mine = json.loads((snap / 'job.json').read_bytes())
    fails += raw_quote_problems(card, (snap / 'prefix.txt').read_text(encoding='utf-8', errors='replace'),
                                isinstance(mine, dict) and isinstance(mine.get('captions'), dict))
    if sent is not None:                             # the claims checked are those in the passage sent
        heard = [q['found'] for q in rep['quotes'] if q['field'] == 'claim']
        rec = json.loads((snap / 'job.json').read_bytes())
        fails += passage_problems(card, rec, heard)
        fails += caption_problems(card, rec)         # a caption job's own rules
        gaps = gap_rule(card, rec)                   # says what the gap rule did, never silent
    else:
        gaps = None
    pages, rows, normed = {}, [], {}
    for k, (ci, si, s) in enumerate(flat):
        c = card['testable_claims'][ci - 1]
        u = s['url'] if isinstance(s.get('url'), str) else ''
        row = {'claim': mask(str(c.get('claim', '')))[:80], 'verdict': c.get('verdict'), 'url': mask(u)}
        none = dict(row, http='0', chars=0, redirects=0, passage_live=None, spacing_insensitive=False)
        if k in unchecked:
            rows.append(dict(none, reason=BUDGET))
            continue
        if k in refused:
            rows.append(dict(none, problem=refused[k]))
            continue
        if u not in pages:
            if budget.exhausted():
                pages[u] = ('0', '', 0, None, BUDGET)
            else:
                budget.pages -= 1
                pages[u] = fetch(u, host / 'pages', budget)
        code, text, redirects, problem, reason = pages[u]
        if problem:
            fails.append(f'source rule: claim {ci} source {si}: {problem}')
            rows.append(dict(none, http=code, redirects=redirects, problem=problem))
            continue
        if text and u not in normed and time.monotonic() < budget.deadline:
            tn = check_card.norm(text)                   # once per page, then each row is a search
            normed[u] = (tn, tn.replace(' ', ''))
        if text and (u not in normed or time.monotonic() >= budget.deadline):
            budget.ran_out = budget.ran_out or 'time'    # matching counts against the total time
            rows.append(dict(none, http=code, redirects=redirects, reason=BUDGET))
            continue
        live, spacing = _match(s.get('passage', ''), *normed[u]) if text else (None, False)   # any readable page
        if text and time.monotonic() >= budget.deadline:   # a match that ends past the allowance is not published
            budget.ran_out = budget.ran_out or 'time'
            rows.append(dict(none, http=code, redirects=redirects, reason=BUDGET))
            continue
        if live is True:
            reason = None                                # a note about blank PDF pages matters only when not found
        elif live is False and reason:
            live = None                                  # not found, but part of the page could not be read
        if live is None and not reason:
            reason = 'the page could not be read'
        rows.append(dict(row, http=code, chars=len(text), redirects=redirects, passage_live=live,
                         spacing_insensitive=spacing, **({'reason': reason} if reason else {})))
    if unchecked:
        budget.ran_out = budget.ran_out or 'rows'
    held = []                                        # a claim none of whose sources was validated is not checked
    for ci, c in enumerate(card['testable_claims'], 1):
        ks = [k for k, (cj, _, _) in enumerate(flat) if cj == ci]
        if c.get('verdict') != 'not checked' and ks and not any(saved[k] for k in ks):
            why = BUDGET if any(k in unchecked for k in ks) else 'no source passed its saved-page check'
            held.append({'claim': ci, 'reason': f'none of its sources was checked against a saved passage ({why})'})
    n = len(rows)
    rep['fails'] = list(fails)                       # the report lists the same problems as the result
    return {'card': True, 'fails': fails, 'quotes_total': len(rep['quotes']), 'quotes_ok': sum(q['found'] for q in rep['quotes']),
            'passages_total': n, 'passages_saved_ok': sum(saved), 'claims_unchecked': held,
            'passages_live_ok': sum(r['passage_live'] is True for r in rows),
            'passages_live_missing': sum(r['passage_live'] is False for r in rows),
            'passages_unconfirmed': sum(r['passage_live'] is None for r in rows), 'rows': rows, 'report': rep,
            **({'gap_rule': gaps} if gaps else {}), **({'copies_withheld': withheld} if withheld else {}),
            'budget': {'ran_out': budget.ran_out, 'seconds': CHECK_S, 'bytes': CHECK_BYTES, 'pages': MAX_FETCHES,
                       'rows': MAX_SOURCE_ROWS, 'unchecked': sum(r.get('reason') == BUDGET for r in rows)}}


def _stage_root(make=True):
    """The application's own staging folder, <temporary folder>/armchair-tracer, made with mode 0700 when it is
    missing (make), or None when it is missing or is not a real folder (no symlink) of this user that only this user
    can open. Its mode must be exactly 0700, so its owner can also write and search it."""
    root = pathlib.Path(tempfile.gettempdir()) / STAGE_DIR
    if make:
        try:
            os.mkdir(root, 0o700)
        except FileExistsError:
            pass
        except OSError:
            return None
    try:
        st = root.lstat()
    except OSError:
        return None
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) != 0o700:
        return None
    return root


def _sweep_stage():
    """Remove the PDF staging folders an interrupted check left behind, only inside the application's own
    staging folder (_stage_root) and only those the host made: a real folder of this user named STAGE*, holding the
    host's marker file (STAGE_MARK, exactly STAGE_MARK_TEXT), untouched for longer than any check can run (STALE_S), so
    a running check keeps its own. Nothing outside that folder is ever selected, whatever its name."""
    root = _stage_root(make=False)
    if root is None:
        return
    for p in root.glob(STAGE + '*'):
        try:
            st = p.lstat()
            if not (stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and _wall_clock() - st.st_mtime > STALE_S):
                continue
            if read_confined(p, STAGE_MARK, len(STAGE_MARK_TEXT)) == STAGE_MARK_TEXT:
                shutil.rmtree(p)
        except OSError:
            pass


def _refusal(host, problem):
    """The result for a job refused before any check (nothing swept, replaced, read for the card or fetched). Its
    check.json is written only into a new host folder; an existing one (an earlier check's evidence) is left as it
    was. Never a pass: the card is not checked and the problem says which checks could not be applied."""
    res = masked({'card': False, 'refused': True, 'reason': problem, 'fails': [problem], 'gap_rule': problem})
    if not os.path.lexists(host):
        host.mkdir()
        (host / 'check.json').write_text(json.dumps(res, indent=1, ensure_ascii=False))
    return res


def run(job, sent=None):
    """Check a finished job; everything is written under host_dir(job), which is replaced, never inside the job. The
    host's record of what it sent is the job's input, found here (sent_record), whether or not the caller
    names it (the bridge passes sent_dir(job)). For a job the bridge made (needs_record), or when a record is
    named, the record and its shape are checked first (record_problem); a job that fails them is refused before
    anything else happens (_refusal), so the result is never a pass. A job made outside the bridge (no record, no
    passage) is checked against its own copies. The live-check budget starts after that. Staging folders
    an interrupted check left behind are removed before the check."""
    job = pathlib.Path(job).resolve()
    host = host_dir(job)
    rec, why = record_problem(job, sent)              # first, before any side effect
    if why:
        return _refusal(host, NO_RECORD.format(why))
    _sweep_stage()
    budget = Budget()
    if host.is_symlink():
        host.unlink()
    elif host.exists():
        shutil.rmtree(host)
    host.mkdir()
    seen = []
    res = _check(job, host, rec, budget, seen)
    res = masked(res)                                # no user information
    if res.get('card') is True:                      # a checked card names the folder the host cannot vouch for
        res['not_checked_for_private_data'] = not_vouched(job)
    if seen:                                         # the agent's files the check read that hold user information
        res['unmasked_originals'] = seen
    (host / 'check.json').write_text(json.dumps(res, indent=1, ensure_ascii=False))
    return res


def main(argv):
    """The command line: recheck one job folder (with the host's record found as the worker finds it). Prints the
    summary, what the gap rule did and each problem; exit 0 only for a card with no problem, 1 for problems, 2 for no
    card."""
    if len(argv) != 1:
        print('usage: python3 host/live_check.py JOB_FOLDER', file=sys.stderr)
        return 2
    r = run(argv[0])
    if not r['card'] and not r.get('refused'):
        print('NO CARD:', r['reason'], r['fails'])
        return 2
    if r.get('refused'):                             # refused before any check
        print('REFUSED: the card was not checked')
    else:
        print(f"quotes {r['quotes_ok']}/{r['quotes_total']} | passages saved {r['passages_saved_ok']}/{r['passages_total']} | "
              f"live {r['passages_live_ok']} ok, {r['passages_live_missing']} missing, {r['passages_unconfirmed']} unconfirmed | "
              f"self-check problems {len(r['fails'])}")
    if r.get('gap_rule'):
        print('gap rule:', r['gap_rule'])
    for f in r['fails']:
        print('problem:', f)
    return 1 if r['fails'] else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
