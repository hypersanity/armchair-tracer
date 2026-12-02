#!/usr/bin/env python3
"""Self-check for an Armchair Tracer card (stdlib only; harness-neutral).

Usage: python3 check_card.py <job_dir>
       python3 check_card.py --format <card.json>   (format only, for archived reference cards)
Checks, with no network:
  1. out/card.json parses and has the required keys;
  2. every transcript quote (prompted_by spans, attribution evidence, claim quotes) is in prefix.txt,
     and each prompted_by quote sits under the stated voice label;
  3. every source passage is in its saved evidence file, whose first line is the cited URL;
  4. no verdict other than "not checked" lacks a source;
  5. every claim has a non-blank evidence_statement (what the evidence shows and does not show);
  6. in a job made from captions (job.json "captions"), every claim's owner, and attribution.originator when the
     stance is "asserts", is exactly job.json captions.speaker.ref: the whole text, nothing added; an originator that
     refers to the speaker in any other way (any stance) must be exactly that text too;
  7. in a job made from captions, the card's caption_language is a plain language name or "not identified" (required
     when job.json captions.language.source is "model": the player did not name the track).
In a job made from captions a quote may run over consecutive lines of prefix.txt (one caption block each) within one
heard stretch, never across a line without a voice (a gap line), and each prompted_by quote's time must be the time of
the line where it starts. Prepared transcripts: a quote lies within one line.
Exit code 0 = all pass, 1 = failures (listed), 2 = card missing or unreadable.
The host program runs the same module, plus a live re-fetch of every cited page.
"""
import json, re, sys, pathlib, unicodedata

REQUIRED = ["id", "mark_time", "speaker_label", "marked_words", "move", "prompted_by", "attribution", "testable_claims", "limits"]
VERDICTS = {"supported", "refuted", "not enough evidence", "conflicting evidence or cherry-picked", "not checked"}
LINE = re.compile(r'^\[((?:\d+:)?\d{2,}):(\d\d)\] «([^»]+)»: (.*)$')   # h:mm:ss, mm:ss, old long minutes
CLAIM_KEYS = ["claim", "owner", "kind", "transcript_quote", "checkable_now", "prior_verdict_without_research", "searches",
              "verdict", "sources", "reasoning"]
SOURCE_KEYS = ["url", "publisher", "date", "passage", "evidence_file", "bears_on"]
PRIORS = VERDICTS - {"not checked"} | {"can't say without research"}
STATEMENT = "evidence_statement"


def statement_ok(c):
    s = c.get(STATEMENT)
    return isinstance(s, str) and bool(s.strip())


def _marks(m):
    """Combining marks (Unicode category M: Hindi vowel signs and the like) stay; other symbols are spaces."""
    return ''.join(c if unicodedata.category(c).startswith('M') else ' ' for c in m.group())


def norm(s):
    s = unicodedata.normalize('NFKC', s or '').lower()
    s = s.replace('\u2019', "'").replace('\u2018', "'").replace('\u201c', '"').replace('\u201d', '"').replace('\u2014', '-').replace('\u2013', '-')
    s = re.sub(r'[*_`>#\[\]]', ' ', s)
    s = re.sub(r'[^\w\s\'"%$.,-]+', _marks, s)
    return re.sub(r'\s+', ' ', s).strip()


def in_text(q, text):
    """True if q (pieces split at '...' must appear in order) is in text after normalising."""
    parts = [norm(p) for p in re.split(r'\.\.\.|…', q or '')]
    parts = [p for p in parts if p]
    if not parts:
        return False
    t, pos = norm(text), 0
    for p in parts:
        i = t.find(p, pos)
        if i < 0:
            return False
        pos = i + len(p)
    return True


def runs(prefix, captions):
    """Where quotes are looked for, as runs of voice lines (time, label, text). A prepared transcript:
    every voice line is a run of its own. A caption job: consecutive voice lines (one caption block each)
    form one run, and any line without a voice (the head, a gap line) ends it."""
    out, cur = [], []
    for l in prefix.split('\n'):
        m = LINE.match(l)
        if m and not captions:
            out.append([(f'{m.group(1)}:{m.group(2)}', m.group(3), m.group(4))])
        elif m:
            cur.append((f'{m.group(1)}:{m.group(2)}', m.group(3), m.group(4)))
        elif cur:
            out.append(cur)
            cur = []
    return out + ([cur] if cur else [])


def places(q, runs_):
    """[(time, label)] of each line where q starts (in_text's rule: pieces split at '...' found in order), in order;
    one entry per line. Within a run the lines are joined by one space, so a quote may run on over the next lines."""
    parts = [norm(p) for p in re.split(r'\.\.\.|…', q or '')]
    parts = [p for p in parts if p]
    out = []
    if not parts:
        return out
    for run in runs_:
        joined, at = '', []
        for k, (_, _, txt) in enumerate(run):
            t = norm(txt)
            if t:
                joined += ' ' if joined else ''
                at.append((len(joined), k))
                joined += t
        hit, i = set(), joined.find(parts[0])
        while i >= 0:
            pos = i + len(parts[0])
            for p in parts[1:]:
                j = joined.find(p, pos)
                if j < 0:
                    break
                pos = j + len(p)
            else:
                hit.add(max(k for off, k in at if off <= i))
            i = joined.find(parts[0], i + 1)
        out += [run[k][:2] for k in sorted(hit)]
    return out


def _loose(s):
    return ' '.join(s.split()).casefold()


def speaker_problems(card, jobj):
    """Rule 6 (the host applies the same rule): in a job made from captions, every claim's owner is
    exactly the job's speaker reference, and an attribution whose stance is "asserts" names exactly that reference as
    its originator; anything added to it, or any other name for whoever spoke, fails. Quoted third parties (another
    stance), named subjects and free prose are not checked here. The host's final check and its standalone recheck run
    this same function on the host's own record of the job; nothing for any other job. An originator that
    refers to the speaker (it begins with the reference, ignoring case and spacing) must be exactly the reference under
    every stance; a claim without an owner key gets the host's own sentence for it, so the self-check, the final
    check and the recheck give one reason."""
    cap = jobj.get('captions') if isinstance(jobj, dict) else None
    if not isinstance(cap, dict) or not isinstance(cap.get('speaker'), dict):
        return []
    ref = cap['speaker'].get('ref')
    out = []
    for i, c in enumerate(card.get('testable_claims') or [], 1):
        if isinstance(c, dict) and 'owner' not in c:
            out.append(f'card.testable_claims[{i - 1}]: missing owner')           # as the host's shape check says
            continue
        owner = c.get('owner') if isinstance(c, dict) else None
        if owner != ref:
            out.append(f'speaker rule: claim {i}: owner must be exactly "{ref}" (captions name no speaker)')
    at = card.get('attribution') if isinstance(card.get('attribution'), dict) else {}
    org = at.get('originator')
    if at.get('speaker_stance') == 'asserts' and org != ref:
        out.append(f'speaker rule: attribution: an asserted claim\'s originator must be exactly "{ref}"')
    elif isinstance(org, str) and isinstance(ref, str) and org != ref and _loose(org).startswith(_loose(ref)):
        out.append(f'speaker rule: attribution: an originator that refers to the speaker must be exactly "{ref}"')
    return out


LANGUAGE = re.compile(r"not identified|[A-Z][^\W\d_]*(?:[ '-][^\W\d_]+){0,4}")
LANGUAGE_MAX = 40


def language_problems(card, jobj):
    """Rule 7: in a job made from captions, caption_language is a plain language name (an English name,
    up to five words, e.g. "German") or "not identified"; required when job.json captions.language.source is
    "model" (the player named no track). The host does not judge which language it is. Nothing for any other job."""
    cap = jobj.get('captions') if isinstance(jobj, dict) else None
    lang = cap.get('language') if isinstance(cap, dict) else None
    if not isinstance(lang, dict):
        return []
    if 'caption_language' not in card:
        return (['language rule: caption_language is missing: give the English name of the language of the captions '
                 '(for example "German"), or "not identified"'] if lang.get('source') == 'model' else [])
    v = card['caption_language']
    if not (isinstance(v, str) and len(v) <= LANGUAGE_MAX and LANGUAGE.fullmatch(v)):
        return [f'language rule: caption_language must be a plain language name (for example "German") or "not '
                f'identified", not {str(v)[:LANGUAGE_MAX]!r}']
    return []


def check(job):
    job = pathlib.Path(job)
    out = job / 'out'
    try:
        card = json.loads((out / 'card.json').read_text())
    except Exception as e:
        return None, [f"out/card.json missing or not JSON: {e}"]
    fails, rep = [], {'quotes': [], 'sources': []}
    for k in REQUIRED:
        if k not in card:
            fails.append(f"missing key: {k}")
    jobj = json.loads((job / 'job.json').read_text())
    ends = lambda s: norm(s).strip(' .,-')          # a dropped leading "..." is not a different mark
    if ends(card.get('marked_words', '')) != ends(jobj['marked_words']):
        fails.append('marked_words differs from job.json')
    caps = isinstance(jobj, dict) and isinstance(jobj.get('captions'), dict)
    found = runs((job / 'prefix.txt').read_text(), caps)       # a caption quote may run over block lines

    def where(q):
        return places(q, found)

    for sp in (card.get('prompted_by') or {}).get('spans') or []:
        h = where(sp.get('quote', ''))
        lab = str(sp.get('speaker_label', '')).strip('«»* ')
        ok_lab = any(l.rstrip('*') == lab for _, l in h)
        rep['quotes'].append({'field': 'prompted_by', 'quote': sp.get('quote', '')[:80], 'found': bool(h), 'label_ok': ok_lab, 'at': h[:2]})
        if not h:
            fails.append(f"prompted_by quote not in prefix.txt: {sp.get('quote', '')[:70]!r}")
        elif not ok_lab:
            fails.append(f"prompted_by quote not under voice «{lab}»: {sp.get('quote', '')[:70]!r}")
        elif caps:                                   # the time of the line where the quote starts
            times = list(dict.fromkeys(t for t, l in h if l.rstrip('*') == lab))
            said = str(sp.get('time', '')).strip().strip('[]')
            if said not in times:
                fails.append(f"prompted_by quote time {said or '(none)'!s} is not the time of the line where it starts in "
                             f"prefix.txt ({' or '.join(times)}): {sp.get('quote', '')[:70]!r}")
    ev = (card.get('attribution') or {}).get('evidence_words') or ''
    if ev.strip():
        h = where(ev)
        rep['quotes'].append({'field': 'attribution', 'quote': ev[:80], 'found': bool(h), 'at': h[:2]})
        if not h:
            fails.append(f"attribution evidence_words not in prefix.txt: {ev[:70]!r}")
    for c in card.get('testable_claims') or []:
        q = c.get('transcript_quote', '')
        h = where(q)
        rep['quotes'].append({'field': 'claim', 'quote': q[:80], 'found': bool(h), 'at': h[:2]})
        if not h:
            fails.append(f"claim transcript_quote not in prefix.txt: {q[:70]!r}")
        v = c.get('verdict')
        if v not in VERDICTS:
            fails.append(f"unknown verdict {v!r}")
        if not statement_ok(c):
            fails.append(f"{STATEMENT} missing or blank (say what the evidence shows and does not show): "
                         f"{c.get('claim', '')[:60]!r}")
        srcs = c.get('sources') or []
        if v not in (None, 'not checked') and not srcs:
            fails.append(f"verdict {v!r} without sources: {c.get('claim', '')[:60]!r}")
        for s in srcs:
            p = out / (s.get('evidence_file') or '')
            txt = p.read_text(errors='replace') if p.is_file() else ''
            first = txt.split('\n', 1)[0].strip() if txt else ''
            url_ok = bool(first) and (s.get('url') or '').rstrip('/') in first
            pas_ok = in_text(s.get('passage', ''), txt)
            rep['sources'].append({'claim': c.get('claim', '')[:60], 'url': s.get('url'), 'evidence_file': s.get('evidence_file'),
                                   'file_ok': p.is_file(), 'url_matches_file': url_ok, 'passage_in_saved': pas_ok,
                                   'passage': (s.get('passage') or '')[:120], 'verdict': v})
            if not p.is_file():
                fails.append(f"evidence file missing: {s.get('evidence_file')}")
            elif not url_ok:
                fails.append(f"first line of {s.get('evidence_file')} is not the cited URL")
            elif not pas_ok:
                fails.append(f"passage not in {s.get('evidence_file')}: {(s.get('passage') or '')[:60]!r}")
    fails += speaker_problems(card, jobj)            # rule 6: a caption job's speaker fields
    fails += language_problems(card, jobj)           # rule 7: a caption job's language field
    rep['fails'] = fails
    check.report = rep          # detail for the host program
    return card, fails


def check_format(card, statement=False):
    """Format only (no job folder, no evidence files). Archived reference cards predate evidence_statement."""
    if not isinstance(card, dict):
        return ['card is not a JSON object']
    fails = [f"missing key: {k}" for k in REQUIRED if k not in card]
    fails += [f"{k} is not an object" for k in ("move", "prompted_by", "attribution") if not isinstance(card.get(k), dict)]
    claims = card.get('testable_claims')
    if not isinstance(claims, list) or len(claims) > 3:
        return fails + ['testable_claims must be a list of at most 3 claims']
    for i, c in enumerate(claims, 1):
        if not isinstance(c, dict):
            fails.append(f"claim {i} is not an object"); continue
        fails += [f"claim {i}: missing key {k}" for k in CLAIM_KEYS if k not in c]
        if c.get('verdict') not in VERDICTS:
            fails.append(f"claim {i}: unknown verdict {c.get('verdict')!r}")
        if c.get('prior_verdict_without_research') not in PRIORS:
            fails.append(f"claim {i}: unknown prior verdict {c.get('prior_verdict_without_research')!r}")
        srcs = c.get('sources')
        if not isinstance(srcs, list) or not all(isinstance(x, dict) for x in srcs):
            fails.append(f"claim {i}: sources must be a list of objects"); continue
        if c.get('verdict') != 'not checked' and not srcs:
            fails.append(f"claim {i}: verdict {c.get('verdict')!r} without sources")
        fails += [f"claim {i}: source {j}: missing key {k}" for j, x in enumerate(srcs, 1) for k in SOURCE_KEYS if k not in x]
        if statement and not statement_ok(c):
            fails.append(f"claim {i}: {STATEMENT} missing or blank")
    return fails


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--format':
        try:
            fails = check_format(json.loads(pathlib.Path(sys.argv[2]).read_text()))
        except (OSError, ValueError) as e:
            print('FAIL:', e); sys.exit(2)
        if fails:
            print(f"{len(fails)} problem(s):"); [print(' -', f) for f in fails]; sys.exit(1)
        print('OK: format passes.'); sys.exit(0)
    job = sys.argv[1] if len(sys.argv) > 1 else '.'
    card, fails = check(job)
    if card is None:
        print('FAIL:', fails[0]); sys.exit(2)
    if fails:
        print(f"{len(fails)} problem(s):"); [print(' -', f) for f in fails]; sys.exit(1)
    n = len(card.get('testable_claims') or [])
    print(f"OK: card passes ({n} claim(s)).")
