#!/usr/bin/env python3
"""Build a verified, self-contained as-heard job, without a model or network.
A job folder holds what the card agent may read: JOB.md (its instructions), job.json (the mark and the passage the
viewer selected), prefix.txt (the transcript heard up to the mark) and a copy of the skill. Every transcript and its
metadata go through one admission policy (admit_doc, admit_cast): a voice label is plain text or none, two labels never
become one after masking, the billed cast is plain text, and both are masked where they are read. Captions come in
through click.source; a copy that holds data/ (prepared transcripts, kept out of the published tree) can also build a
job for a registered mark from the command line. Each prefix line is written from its timed words, never from a
turn's stored text.
"""
import argparse
import hashlib
from itertools import groupby
import json
import math
import pathlib
import re
import shutil
import stat

ROOT = pathlib.Path(__file__).resolve().parent.parent
SKILL = ROOT / 'skill' / 'armchair-tracer'      # the skill every job gets a copy of

JOB_MD = """You are running the armchair-tracer skill. The job folder is {job} (your working directory).
Read ./skill/armchair-tracer/SKILL.md and follow it exactly for the mark described in ./job.json,
using ./prefix.txt as the only record of the conversation. Write the card to ./out/card.json and the
cited page texts to ./out/evidence/. If you can run commands, finish by running
`python3 skill/armchair-tracer/scripts/check_card.py .` and fixing whatever it reports; if you
cannot, check the card against the same rules by reading it (the host re-runs the script either way).
Do not read or write files outside this folder and do not install software.
Reply with one line: DONE, or FAILED: <reason>.
"""
# Bridge jobs: the same instructions without the absolute path, so a job's inputs do not depend on where it is built.
# they also name the passage the viewer selected (job.json "passage"), which may start before the marked words.
# and say that each claim's transcript_quote must come from that passage (the host checks it).
JOB_MD_SPAN = JOB_MD.replace('The job folder is {job} (your working directory).', 'Your working directory is the job folder.'
                             ).replace('of the conversation. Write the card',
                                       'of the conversation.\nThe "passage" in ./job.json lists the words the viewer selected to check, in order, one\n'
                                       'piece per voice turn, ending with the marked words: check the claims made in that passage;\n'
                                       'the earlier lines of ./prefix.txt are context only. Quote each claim\'s transcript_quote from\n'
                                       'the passage: the host fails a card whose claim is quoted only from earlier lines.\n'
                                       '"passage_gaps" in ./job.json lists each place where the viewer left sentences out, as the\n'
                                       '[piece, character offset] of the "[\u2026]" the host put there: never join the words on its two\n'
                                       'sides into one quote. A "[\u2026]" at any other place is part of the transcript.\nWrite the card')
# the gap rule refers to the recorded gaps (job.json passage_gaps), never to every "[…]" in the passage.
# a job made from on-screen captions says what that transcript is, how gaps look and how the speaker is
# named (job.json "captions"). It asks for the whole speaker reference as each claim's owner (and as an
# asserted originator), nothing added, which is the rule the card agent's check_card.py and the host's final check
# both apply (check_card.speaker_problems); how the speaker uses a claim goes in the fields meant for it.
# each prefix line is one caption block with its estimated time; a quote may run over consecutive
# lines of one heard stretch and its time is the time of the line where it starts (check_card.py checks both).
# the captions may be in any language: quotes stay verbatim, never translated, the card's own text stays English, and the
# card names the captions' language in "caption_language" (required when the player did not name the track).
JOB_MD_CAPTIONS = JOB_MD_SPAN.replace('sides into one quote. A "[\u2026]" at any other place is part of the transcript.\n',
                                      'sides into one quote. A "[\u2026]" at any other place is part of the transcript.\n'
                                      'This transcript is YouTube\'s on-screen captions as the viewer heard them, not a\n'
                                      'transcription: word times are estimated, nothing was checked by ear, and captions carry no\n'
                                      'speakers (every line is \u00ab\u2013\u00bb). Each line of ./prefix.txt is one caption block, with\n'
                                      'the time it was first shown; a quote may run on over the next lines of the same stretch, and\n'
                                      'its time is the time of the line where it starts (check_card.py checks each prompted_by\n'
                                      'quote\'s time). A line in square brackets without a voice\n'
                                      '("[skipped ...]", "[captions off ...]", "[left out ...]") marks a stretch not heard as captions:\n'
                                      'it is not dialogue, and no quote or claim joins the words on its two sides (the host fails\n'
                                      'a card that does). Refer to whoever spoke only as "captions"."speaker"."ref" in ./job.json:\n'
                                      'set every claim\'s "owner" to exactly that text, the whole of it with nothing added before or\n'
                                      'after it; when attribution.speaker_stance is "asserts", set attribution.originator to exactly\n'
                                      'that text too. If the ref is "the speaker of this passage", the owner is "the speaker of this\n'
                                      'passage", never "the speaker of this passage; reading from an article". Say how the speaker\n'
                                      'uses a claim (reporting an article, quoting someone) in the claim, attribution.speaker_stance,\n'
                                      'attribution.evidence_words and the claim\'s reasoning, never in owner: the owner example in\n'
                                      'SKILL.md is for transcripts with voices and does not apply to this job. check_card.py checks\n'
                                      'this, and the host applies the same rule. Never name the speaker any other way (people the\n'
                                      'speaker talks about or quotes keep their names). Quote the captions exactly as ./prefix.txt has\n'
                                      'them. The captions may be in any language: never translate a quote, and write the card\'s own\n'
                                      'text in English. Set the card\'s "caption_language" to the English name of the language the\n'
                                      'captions are in (for example "German"), or "not identified" if you cannot tell.\n'
                                      '"captions"."language" in ./job.json says whether the player named the track ("source":\n'
                                      '"player", with its "name") or left the language to you ("source": "model"); check_card.py\n'
                                      'requires caption_language when it is left to you.\n')


def clock(x):
    """One clock rule everywhere (prefix, card, Copy, list, made_with; lib.js clockText is its twin):
    MM:SS below one hour, H:MM:SS from one hour on."""
    m, s = int(x // 60), int(x % 60)
    return f"{m:02d}:{s:02d}" if m < 60 else f"{m // 60}:{m % 60:02d}:{s:02d}"


# Marks registered with a cut-off rounded to 0.01 s (444.96 for a word that ends at 444.96000000000004) have their
# pinned prefixes rebuilt with this tolerance: the compatibility path, used only by verified_prefix for a registered
# mark without a window. Every selection made by a click (click.py) uses the strict cut-off, the exact end of its last
# word, like the click rule: nothing that ends after it is shown or sent.
LEGACY_PIN_SLACK_S = 0.005


def legacy_positions(turns, ti, cutoff_s, slack=0.0):
    """The (turn, index) of every word the renderer without a window puts in the prefix, in order.
    the words of the earlier turns and of the marked turn that end by the cut-off (filtered by word end, not by when
    their turn starts). Strictly by the cut-off; `slack` is for the registered marks only."""
    return [(i, j) for i, x in enumerate(turns[:ti + 1]) for j, w in enumerate(x['words']) if w[2] <= cutoff_s + slack]


def _legacy_prefix(turns, mark_start_s, cutoff_s, slack=0.0):
    # the marked turn: the last turn starting at or before the mark start
    ti = max(i for i, t in enumerate(turns) if t['start'] <= mark_start_s + 1e-6)
    pos = legacy_positions(turns, ti, cutoff_s, slack)
    kept = [turns[ti]['words'][j] for i, j in pos if i == ti]
    assert kept, 'no marked words kept'
    lines = []
    for i, x in enumerate(turns[:ti + 1]):
        ws = [x['words'][j] for k, j in pos if k == i]
        if not ws:
            continue
        # an earlier turn all of whose words end by the cut-off keeps its text; otherwise only those words are
        # shown, and a line's clock is its first shown word's start. The turn's inferred mark (*) only while an
        # inferred word is still shown
        text = joined(ws) if i < ti and len(ws) == len(x['words']) else ' '.join(w[0] for w in ws)   # timed words
        star = '*' if x['inferred'] and any(w[3] for w in ws) else ''
        lines.append(f"[{clock(ws[0][1])}] «{x['speaker']}{star}»: {text}")
    txt = '\n'.join(lines)
    # zero-leak: every word shown ended by the cut-off (the same cut-off and tolerance as the selection)
    assert all(turns[i]['words'][j][2] <= cutoff_s + slack for i, j in pos), 'a shown word ends after the cut-off'
    return txt, ti


CLIP = re.compile(r'[a-zA-Z0-9_-]{11}')
KEY = re.compile(r'[a-zA-Z0-9_-]+')
PIN = re.compile(r'[0-9a-f]{64}')
BOUNDS = ('window_start_s', 'window_end_s')
TARGET = ('mark_start_s', 'cutoff_s', 'speaker', 'marked_words')


def require(ok, message):
    if not ok:
        raise ValueError(message)


LABEL_MAX = 64            # characters in a voice label
CAST_MAX = 400            # characters in a billed cast


def _plain(s, limit):
    """Plain text: a string of 1 to `limit` printable characters, no surrounding space, no « or » (they frame
    a label in the prefix)."""
    return (isinstance(s, str) and 0 < len(s) <= limit and s.isprintable() and s.strip() == s
            and '\u00ab' not in s and '\u00bb' not in s)


def admit_cast(cast):
    """The billed cast as admitted: plain text, masked. Refuses anything else, without echoing it."""
    from live_check import mask
    require(_plain(cast, CAST_MAX), f'admission rule: the billed cast must be plain text (1 to {CAST_MAX} printable '
            'characters)')
    return mask(cast)


def admit_doc(doc):
    """An export as admitted: its words valid (_validate_words), every voice label plain text or none, no two
    labels that become one after masking; returned with mask() applied to every word, turn text and label (a word's
    times and inference bit are kept; mask never adds whitespace, so a word stays one word). Refuses without echoing a
    label."""
    from live_check import mask
    require(isinstance(doc, dict) and isinstance(doc.get('turns'), list) and doc['turns']
            and all(isinstance(t, dict) for t in doc['turns']), 'admission rule: the export has no list of turns')
    seen = {}
    for i, t in enumerate(doc['turns']):
        s = t.get('speaker')
        require(s is None or _plain(s, LABEL_MAX), f'admission rule: turn {i}: a voice label must be plain text '
                f'(1 to {LABEL_MAX} printable characters, no \u00ab or \u00bb) or none')
        if s is not None:
            require(seen.setdefault(mask(s), s) == s, f'admission rule: turn {i}: two voice labels become one after '
                    'masking')
    _validate_words(doc['turns'])
    turns = [dict(t, words=[[mask(w[0])] + list(w[1:]) for w in t['words']],
                  **({'text': mask(t['text'])} if isinstance(t.get('text'), str) else {}),
                  **({'speaker': mask(t['speaker'])} if isinstance(t.get('speaker'), str) else {})) for t in doc['turns']]
    return dict(doc, turns=turns)


def joined(words):
    """A line's text from its timed words, as the prepared export writes a turn's text (tokens joined by one space, no space
    before , . ? ! ; :)."""
    return re.sub(r'\s+([,.?!;:])', r'\1', ' '.join(w[0] for w in words)).strip()


def safe_id(value, pattern, field):
    require(isinstance(value, str) and pattern.fullmatch(value), f'invalid {field}: {value!r}')


def number(x):
    return type(x) in (int, float) and math.isfinite(x)


def read_json(path):
    def unique(pairs):
        obj = {}
        for key, value in pairs:
            require(key not in obj, f'{path}: duplicate key {key!r}')
            obj[key] = value
        return obj
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


PREPARED_FILE = ROOT / 'data' / 'prepared-clips.json'
PREPARED_KEYS = {'_note', 'exports', 'fixed_windows', 'registry_clip', 'held_note_sha256'}


def prepared(path=PREPARED_FILE):
    """What a copy with prepared transcripts in data/ says about them (data/prepared-clips.json), or {} when the file
    is absent (the published tree has no data/): "exports" {video id: sha256 of its data/<id>.turns-v2.json} for the
    developer check (install.py check --dev), "fixed_windows" {video id: [start, end]} for a clip whose marks must use
    exactly that window, "registry_clip" the video of the marks registered without a window, and
    "held_note_sha256" a clip note that is never copied into a job. Strict: a malformed file is a ValueError."""
    if not path.is_file():
        return {}
    doc = read_json(path)
    require(isinstance(doc, dict) and set(doc) <= PREPARED_KEYS, f'{path}: an object with only {sorted(PREPARED_KEYS)}')
    ex, fw = doc.get('exports', {}), doc.get('fixed_windows', {})
    require(isinstance(ex, dict) and all(CLIP.fullmatch(k) and isinstance(v, str) and PIN.fullmatch(v)
                                         for k, v in ex.items()), f'{path}: exports must map video ids to sha256 values')
    require(isinstance(fw, dict) and all(CLIP.fullmatch(k) and isinstance(v, list) and len(v) == 2
                                         and all(number(x) for x in v) and 0 <= v[0] <= v[1] for k, v in fw.items()),
            f'{path}: fixed_windows must map video ids to [start, end]')
    rc, held = doc.get('registry_clip'), doc.get('held_note_sha256')
    require(rc is None or (isinstance(rc, str) and CLIP.fullmatch(rc)), f'{path}: registry_clip must be a video id')
    require(held is None or (isinstance(held, str) and PIN.fullmatch(held)), f'{path}: held_note_sha256 must be a sha256')
    return doc


PREPARED = prepared()
FIXED_WINDOWS = {k: tuple(v) for k, v in PREPARED.get('fixed_windows', {}).items()}
REGISTRY_CLIP = PREPARED.get('registry_clip')       # None: no registered marks
HELD_NOTE_SHA256 = PREPARED.get('held_note_sha256')  # None: no note is held back


def _window_rule(clip):
    a, b = FIXED_WINDOWS[clip]
    return f'{clip} requires the {a:g}–{b:g} s window'


def load_mark(mid, clip=None):
    safe_id(mid, KEY, 'mark id')
    data = ROOT / 'data'
    if clip is None:
        registry = read_json(data / 'marks-step1.json')
        require(mid in registry, f'unknown legacy mark {mid!r}')
        mark = {**registry[mid], 'id': mid}
    else:
        safe_id(clip, CLIP, 'clip id')
        env = read_json(data / 'marks' / f'{clip}.json')
        require(isinstance(env, dict) and set(env) == {'clip','marks','cast',*BOUNDS}, 'invalid marks envelope')
        require(env['clip'] == clip and isinstance(env['cast'], str) and env['cast'].strip(), 'invalid clip or billed cast')
        require(all(number(env[k]) for k in BOUNDS) and 0 <= env[BOUNDS[0]] <= env[BOUNDS[1]], 'invalid window')
        if clip in FIXED_WINDOWS:
            require((env['window_start_s'], env['window_end_s']) == FIXED_WINDOWS[clip], _window_rule(clip))
        registry = env['marks']
        require(isinstance(registry, dict), 'marks must be an object')
        for key in registry:
            safe_id(key, KEY, 'mark id')
        require(mid in registry, f'unknown mark {mid!r} in {clip}')
        rec = registry[mid]
        require(isinstance(rec, dict) and set(TARGET) <= set(rec) <= {*TARGET, 'prefix_sha256'},
                f'{mid}: invalid mark fields (overrides are not allowed)')
        require(number(rec['mark_start_s']), 'invalid mark start')
        mark = {**rec, **{k:env[k] for k in ('clip','cast',*BOUNDS)}, 'id':mid, 'mark_time':clock(rec['mark_start_s'])}
    safe_id(mark['clip'], CLIP, 'clip id')
    return mark


def _validate_words(turns):
    previous = -math.inf
    for i, turn in enumerate(turns):
        words = turn['words']
        require(words and number(turn['start']), f'turn {i}: missing words or start')
        for j, w in enumerate(words):
            require(isinstance(w,(tuple,list)) and len(w) == 4, f'{i}:{j}: invalid word tuple')
            token, start, end, inf = w
            require(isinstance(token,str) and token.strip() and token.splitlines() == [token]
                    and type(inf) is bool,
                    f'{i}:{j}: invalid token or inference bit')
            require(number(start) and number(end) and previous <= start <= end, f'{i}:{j}: invalid word times')
            previous = start
        require(words[0][1] == turn['start'], f'turn {i}: start differs from first word')


def _marked_span(words, start, end, text):
    require(isinstance(text, str) and text.strip(), 'empty marked words')
    starts = [j for j,w in enumerate(words) if w[1] == start]
    ends = [j for j,w in enumerate(words) if w[2] == end]
    matches = [(a,b) for a in starts for b in ends if a <= b and
               ' '.join(w[0] for w in words[a:b+1]) == text]
    require(len(matches) == 1, 'no unique verbatim span at the exact marked times')
    return matches[0]


def _check_positions(turns, positions, ti, first, last, low, high, speaker):
    """Independent source walk: inclusion, order and the final contiguous marked suffix."""
    expected = [(i,j) for i,t in enumerate(turns) for j,w in enumerate(t['words'])
                if (i,j) <= (ti,last) and low <= w[1] and w[2] <= high]
    suffix = [(ti,j) for j in range(first,last+1)]
    require(positions == expected and positions[-len(suffix):] == suffix and turns[ti]['speaker'] == speaker,
            'prefix invariant failed: positions differ, or selected words or label lost')


def window_positions(turns, ti, last, window_start_s, cutoff_s):
    """The (turn, index) of every word the window renderer puts in the prefix, in order: words of the
    turns up to the marked one (the marked turn up to its last marked word) that start in the window and end by the
    cut-off. Overlapping word times never admit a word that ends after the cut-off."""
    positions = []
    for i, turn in enumerate(turns[:ti + 1]):
        source = turn['words'][:last + 1] if i == ti else turn['words']
        positions.extend((i, j) for j, word in enumerate(source)
                         if word[1] >= window_start_s and word[2] <= cutoff_s)
    return positions


def _window_prefix(turns, mark_start_s, cutoff_s, *, window_start_s, window_end_s, D, speaker, marked_words):
    times = (window_start_s, mark_start_s, cutoff_s, window_end_s, D)
    require(all(number(x) for x in times) and 0 <= window_start_s <= mark_start_s <= cutoff_s <= window_end_s <= D,
            'target outside window or invalid bounds')
    _validate_words(turns)
    ti = max((i for i,t in enumerate(turns) if t['start'] <= mark_start_s), default=-1)
    require(ti >= 0 and speaker is not None and turns[ti]['speaker'] == speaker, 'target turn or speaker mismatch')
    first,last = _marked_span(turns[ti]['words'], mark_start_s, cutoff_s, marked_words)
    lines = [f'Window starts at {clock(window_start_s)}; earlier audio omitted.'] if window_start_s else []
    positions = window_positions(turns, ti, last, window_start_s, cutoff_s)
    _check_positions(turns, positions, ti, first, last, window_start_s, cutoff_s, speaker)
    for i, group in groupby(positions, key=lambda pos: pos[0]):
        turn = turns[i]
        words = [turn['words'][j] for _, j in group]
        label = '–' if turn['speaker'] is None else turn['speaker']
        star = '*' if any(w[3] for w in words) else ''
        tokens = ' '.join(w[0] for w in words)
        lines.append(f'[{clock(words[0][1])}] «{label}{star}»: {tokens}')
    return '\n'.join(lines), ti


def build_prefix(turns, mark_start_s, cutoff_s, slack=0.0, **window):
    if not window:
        return _legacy_prefix(turns, mark_start_s, cutoff_s, slack)
    return _window_prefix(turns, mark_start_s, cutoff_s, **window)


def verified_prefix(mark, turns_file, *, author=False):
    safe_id(mark['id'], KEY, 'mark id'); safe_id(mark['clip'], CLIP, 'clip id')
    doc = read_json(pathlib.Path(turns_file))
    require(isinstance(doc, dict) and doc.get('id') == mark['clip'], 'turns header does not match clip')
    doc = admit_doc(doc)                                # the same admission as a click
    window = {}
    if any(k in mark for k in BOUNDS) or mark['clip'] != REGISTRY_CLIP:
        require(all(k in mark for k in BOUNDS), 'missing window bounds')
        if mark['clip'] in FIXED_WINDOWS:
            require((mark['window_start_s'],mark['window_end_s']) == FIXED_WINDOWS[mark['clip']],
                    f"invalid window for {mark['clip']}")
        window = {k:mark[k] for k in (*BOUNDS,'speaker','marked_words')}
        window['D'] = doc['D']
    require(not author or window, 'author mode requires an explicit clip set')
    slack = 0.0 if window else LEGACY_PIN_SLACK_S       # the compatibility path for the registered marks
    txt,_ = build_prefix(doc['turns'], mark['mark_start_s'], mark['cutoff_s'], slack, **window)
    digest = hashlib.sha256(txt.encode('utf-8')).hexdigest()
    if not author or 'prefix_sha256' in mark:
        safe_id(mark.get('prefix_sha256'), PIN, 'prefix_sha256')
        require(digest == mark['prefix_sha256'], f"{mark['id']}: prefix differs from stored SHA-256")
    return txt, digest


def _note_bytes(data, clip):
    path = data / 'clip-notes' / f'{clip}.md'
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return None
    require(stat.S_ISREG(mode), f'{path}: note is not a regular file')
    note = path.read_bytes()
    require(hashlib.sha256(note).hexdigest() != HELD_NOTE_SHA256, 'clip note withheld: it is never copied into a job')
    return note


def build_job(mark, turns_file, job_dir):
    txt, digest = verified_prefix(mark, turns_file)
    return write_job(mark, txt, digest, turns_file, job_dir)


def write_job(mark, txt, digest, turns_file, job_dir, job_md=JOB_MD, passage=None, exclude=None, passage_words=None,
              passage_gaps=None, transcript_source=None, extra=None):
    """turns_file None (a caption job: the transcript came with the message) means no clip note and no source
    folder to keep apart; `extra` adds keys to job.json (a caption job's "captions")."""
    source = pathlib.Path(turns_file).resolve() if turns_file is not None else None
    note = _note_bytes(pathlib.Path(turns_file).parent, mark['clip']) if turns_file is not None else None
    require(not pathlib.Path(job_dir).is_symlink(), 'job directory cannot be a symlink')
    job = pathlib.Path(job_dir).resolve()
    inputs = (ROOT, SKILL) + ((source,) if source is not None else ())
    require(not any(job == p or job in p.parents for p in inputs)
            and (source is None or source.parent not in job.parents) and SKILL not in job.parents, 'job overlaps its inputs')
    if job.exists():
        shutil.rmtree(job)
    (job / 'out' / 'evidence').mkdir(parents=True)
    (job / 'prefix.txt').write_bytes(txt.encode('utf-8'))
    j = {'id': mark['id'], 'clip': f"YouTube video {mark['clip']}", 'cast_as_billed': admit_cast(mark['cast']),
         'cast_note': 'which voice label is which person is NOT known; refer to voices by label',
         'mark_time': mark['mark_time'], 'speaker_label': mark['speaker'], 'marked_words': mark['marked_words'],
         **({'passage': passage} if passage is not None else {}),
         **({'exclude': exclude} if exclude else {}),          # greyed-out sentences, by first word
         **({'passage_words': passage_words} if passage is not None and passage_words is not None else {}),
         **({'passage_gaps': passage_gaps} if passage is not None and passage_gaps is not None else {}),
         **({'transcript_source': transcript_source} if transcript_source else {}),   # a transcribed video's source
         'prefix_sha256': digest, 'has_clip_notes': note is not None}
    j.update({k:mark[k] for k in BOUNDS if k in mark})
    j.update(extra or {})
    if note is not None:
        (job / 'clip-notes.md').write_bytes(note)
    (job / 'job.json').write_text(json.dumps(j, indent=1, ensure_ascii=False), encoding='utf-8')
    (job / 'JOB.md').write_text(job_md.replace('{job}', str(job)), encoding='utf-8')
    shutil.copytree(SKILL, job / 'skill' / 'armchair-tracer', ignore=shutil.ignore_patterns('__pycache__'))
    return j


def turns_path(mark):
    safe_id(mark['clip'], CLIP, 'clip id')
    return ROOT / 'data' / f"{mark['clip']}.turns-v2.json"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('mark'); ap.add_argument('job_dir', nargs='?'); ap.add_argument('--clip')
    ap.add_argument('--print-prefix-sha', action='store_true'); a = ap.parse_args(argv)
    if a.print_prefix_sha and (a.clip is None or a.job_dir is not None):
        ap.error('--print-prefix-sha requires --clip and no job directory')
    if not a.print_prefix_sha and a.job_dir is None:
        ap.error('a job directory is required')
    mark = load_mark(a.mark, a.clip)
    if a.print_prefix_sha:
        print(*verified_prefix(mark, turns_path(mark), author=True), sep='\n')
    else:
        j = build_job(mark, turns_path(mark), a.job_dir)
        print(a.mark, 'verified prefix:', j['prefix_sha256'])


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, KeyError) as e:
        raise SystemExit(str(e))
