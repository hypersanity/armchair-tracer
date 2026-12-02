#!/usr/bin/env python3
"""Click -> marked span: what the viewer selected, worked out by the host from the transcript it was given.

The transcript is the caption snapshot the overlay sends with the message (captions.admit: the words heard up to the
Mark, every voice "–"), or, in a copy that holds data/, a prepared export for that video (it then takes precedence and
captions sent for it are refused). Both go through build_job's one admission policy (admit_doc, admit_cast) and are
masked where they are read, so the preview, the job, the prompt and the card hold the same masked text.
The clicked sentence (the anchor) is the sentence containing the last whole window word whose end <= the click
time, from the sentence's first word to that word. Grace (exports only, never captions): if that sentence's first word
started less than GRACE_S before the click and an earlier sentence exists in the window, the earlier sentence is the
anchor instead, unless its last word finishes after the click: the selection never ends after the click. `back`
extends the selection by whole sentences (any voice) before the anchor; the end never moves, so the as-heard prefix
is the anchor's whatever the selection. A proposed start is mapped to such a sentence start by proposed_back.
Every renderer uses the strict cut-off (the selection's last word's own end), so nothing heard after the click is
shown or sent; only registered marks keep their rounding tolerance (build_job.LEGACY_PIN_SLACK_S). A selection
records its word count (passage_words) and where its gap markers are (passage_gaps, empty when there is no gap), so a
"[…]" said in the transcript is never taken for a gap. A caption selection lists each stretch not heard between two of
its turns (skips_before on a sentence, passage_skips in the job), and the prefix names it on a line of its own.
A caption preview's click time is the snapshot's own Mark: the time sent must round down to that whole millisecond,
and the Mark itself is used (one clock). "round down" allows for binary fractions: the time in milliseconds plus a
millionth of a millisecond (one nanosecond) is rounded down, so a Mark at most about a nanosecond below a whole
millisecond counts as that millisecond (90.000999999 s is the Mark 90.001 s); anything further below counts as the
millisecond before. The overlay's markMs() uses the same rule.
Usage (offline check): python3 host/click.py VIDEO_ID SECONDS [BACK]
"""
import hashlib
import json
import math
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build_job as bj  # noqa: E402
from live_check import mask  # noqa: E402

GRACE_S = 1.0
# A sentence ends at a token ending in . ? or !, optionally followed by closing quotes or brackets ...
END = re.compile('[.?!]["\'\u201d\u2019)\\]}\u00bb]*$')
# ... except these title abbreviations, as exact tokens.
TITLES = frozenset({'Dr.', 'Mr.', 'Mrs.', 'Ms.', 'St.'})
MAX_BACK = 10000
PROPOSAL_LOOKBACK_S = 90          # a proposed start lies at most this far before the anchor's last word
PROPOSAL_WORDS = (1, 12)          # how many start_words a proposal may copy
CLOCK = re.compile(r'(?:[0-9]+:[0-5][0-9]|[0-9]{2}):[0-5][0-9]')   # mm:ss or h:mm:ss
CAPTION_UNIT_WORDS = 20           # a caption unit also ends at a block end once it holds this many words
GAP = '[\u2026]'                    # where greyed-out sentences leave a gap between sentences that are sent


def ends_sentence(token):
    return token not in TITLES and END.search(token) is not None


def source(clip, captions=None):
    """The export, window and billed cast for a video that has one; for any other video, the captions heard up to the
    Mark (captions.admit), or a refusal when none were sent."""
    bj.require(isinstance(clip, str) and bj.CLIP.fullmatch(clip) is not None, f'video rule: invalid video id {clip!r}')
    data = bj.ROOT / 'data'
    turns_file = data / f'{clip}.turns-v2.json'
    if not turns_file.is_file():
        bj.require(captions is not None, f'video rule: no transcript export for {clip}')
        import captions as caption_source     # the snapshot sent with this message, nothing else
        return caption_source.admit(clip, captions)
    bj.require(captions is None, f'video rule: {clip} has a prepared transcript; captions are not used for it')
    doc = bj.read_json(turns_file)
    bj.require(isinstance(doc, dict) and doc.get('id') == clip and bj.number(doc.get('D')),
               'video rule: export header does not match the video')
    doc = bj.admit_doc(doc)               # one admission and masking policy for every route
    if (data / 'marks' / f'{clip}.json').is_file():
        env = bj.read_json(data / 'marks' / f'{clip}.json')
        bj.require(isinstance(env, dict) and env.get('clip') == clip and isinstance(env.get('cast'), str)
                   and env['cast'].strip() and all(bj.number(env.get(k)) for k in bj.BOUNDS)
                   and 0 <= env['window_start_s'] <= env['window_end_s'] <= doc['D'], 'video rule: invalid marks envelope')
        if clip in bj.FIXED_WINDOWS:
            bj.require((env['window_start_s'], env['window_end_s']) == bj.FIXED_WINDOWS[clip], bj._window_rule(clip))
        return dict(clip=clip, doc=doc, turns_file=turns_file, low=env['window_start_s'], high=env['window_end_s'],
                    cast=bj.admit_cast(env['cast']), legacy=False)          # admitted and masked
    bj.require(clip == bj.REGISTRY_CLIP, f'video rule: no mark set for {clip}')
    casts = {m['cast'] for m in bj.read_json(data / 'marks-step1.json').values() if m.get('clip') == clip}
    bj.require(len(casts) == 1, 'video rule: legacy marks disagree on the billed cast')
    return dict(clip=clip, doc=doc, turns_file=turns_file, low=0, high=doc['D'], cast=bj.admit_cast(casts.pop()),
                legacy=True)


def sentences(turns, low, high, breaks=frozenset()):
    """(flat words, units): every word as (turn, index in turn, row); units = lists of flat indices of whole
    window words, split after a sentence end and at every turn change. For captions, `breaks` holds the
    flat index of each caption block's last word, where a unit of CAPTION_UNIT_WORDS words or more also ends (auto
    captions carry no punctuation, so a heard stretch would otherwise be one unit)."""
    words = [(ti, j, w) for ti, t in enumerate(turns) for j, w in enumerate(t['words'])]
    units, cur = [], []
    for g, (ti, _, w) in enumerate(words):
        if not (low <= w[1] and w[2] <= high):
            continue
        if cur and words[cur[-1]][0] != ti:
            units.append(cur); cur = []
        cur.append(g)
        if ends_sentence(w[0]) or (g in breaks and len(cur) >= CAPTION_UNIT_WORDS):
            units.append(cur); cur = []
    if cur:
        units.append(cur)
    return words, units


def _breaks(src):
    """The flat indices where a caption unit may end at a block end (none for an export)."""
    return frozenset(src['captions']['breaks']) if src.get('captions') else frozenset()


def heard(src, last):
    """The flat indices of the words the clip's own renderer puts in the prefix for a selection ending at `last`,
    in order (build_job.window_positions / legacy_positions). Words whose times overlap the marked word and end after
    it are not among them."""
    turns = src['doc']['turns']
    flat = [(i, j) for i, t in enumerate(turns) for j, _ in enumerate(t['words'])]
    ti, last_j = flat[last]
    if src['legacy']:
        pos = bj.legacy_positions(turns, ti, turns[ti]['words'][last_j][2])
    else:
        pos = bj.window_positions(turns, ti, last_j, src['low'], turns[ti]['words'][last_j][2])
    at = {p: g for g, p in enumerate(flat)}
    return [at[p] for p in pos]


def _exclusions(exclude, units, us, uj, strict):
    """The greyed-out sentences of a selection (units us..uj, uj the anchor), as their first words' indices,
    sorted. Each must be a whole number naming the first word of a sentence in the selection other than the clicked
    one; `strict` (Send) refuses any other index, otherwise (a preview) one outside the selection is dropped."""
    bj.require(isinstance(exclude, list) and len(exclude) <= MAX_BACK and all(type(x) is int for x in exclude)
               and len(set(exclude)) == len(exclude), 'span rule: exclude must list distinct sentence starts')
    starts = {units[u][0] for u in range(us, uj)}
    bj.require(units[uj][0] not in exclude, 'span rule: the clicked sentence cannot be greyed out')
    bj.require(not strict or all(x in starts for x in exclude),
               'span rule: a greyed-out sentence must be a sentence of the selection')
    return sorted(x for x in exclude if x in starts)


def _span(src, words, units, us, first, last, exclude=(), **extra):
    """A selection: `first` (a sentence start, unit `us`) up to `last`; the anchor is the sentence holding `last`,
    from its start to `last`. words/speaker/time/inferred describe the anchor (the marked words); passage lists the
    selection in pieces, one per voice turn. Only the words the renderer puts in the prefix;
    `sentences` lists the selection's sentences for the preview; greyed-out sentences (`exclude`) are not in the
    passage, and a gap they leave between sentences that are sent shows as GAP; passage_words counts the words sent."""
    uj = next(u for u in range(us, len(units)) if last in units[u])
    a0 = units[uj][0]
    ti = words[a0][0]
    anchor = [words[g][2] for g in range(a0, last + 1)]
    ok = set(heard(src, last))
    pieces, sentences, gap, sent, n, gaps = [], [], False, False, 0, []
    skips, seen_turn = [], None                   # typed stretches not heard (caption sources only)
    for u in range(us, uj + 1):
        gs = [g for g in units[u] if g in ok and first <= g <= last]
        if not gs:
            continue
        rows = [words[g][2] for g in gs]
        out = units[u][0] in exclude
        here = words[gs[0]][0]
        before = [g['text'] for g in skips_between(src, seen_turn, here)] if seen_turn is not None else []
        seen_turn = here
        sentences.append(dict(first=units[u][0], last=gs[-1], turn=words[gs[0]][0],
                              speaker_label=src['doc']['turns'][words[gs[0]][0]]['speaker'],
                              inferred=any(r[3] for r in rows), time=bj.clock(rows[0][1]),
                              words=' '.join(r[0] for r in rows), anchor=u == uj, excluded=out,
                              **({'skips_before': before} if src.get('captions') else {})))
        if out:
            gap = sent
            continue
        for k, g in enumerate(gs):
            t, _, r = words[g]
            if not pieces or pieces[-1][0] != t:
                skips += [dict(before_piece=len(pieces), from_s=x['from_ms'] / 1000, to_s=x['to_ms'] / 1000,
                               reason=x['reason'], text=x['text']) for x in skips_between(src, pieces[-1][0], t)] \
                    if pieces else []
                pieces.append((t, [], []))
            if k == 0 and gap:
                gaps.append([len(pieces) - 1, len(' '.join(pieces[-1][2] + ['']))])    # where the marker starts
                pieces[-1][2].append(GAP)
            pieces[-1][1].append(r)
            pieces[-1][2].append(r[0])
        gap, sent, n = False, True, n + len(gs)
    passage = [dict(speaker_label=src['doc']['turns'][t]['speaker'], inferred=any(r[3] for r in rows),
                    time=bj.clock(rows[0][1]), start_s=rows[0][1], words=' '.join(tokens))
               for t, rows, tokens in pieces]
    return dict(video_id=src['clip'], first=first, last=last, mark_start_s=words[first][2][1],
                cutoff_s=words[last][2][2], speaker_label=src['doc']['turns'][ti]['speaker'],
                inferred=any(r[3] for r in anchor), mark_time=bj.clock(words[a0][2][1]),
                words=' '.join(r[0] for r in anchor), can_back=us > 0, anchor_first=a0,
                anchor_start_s=words[a0][2][1], passage=passage, passage_words=n, passage_gaps=gaps,
                sentences=sentences, exclude=list(exclude), **({'passage_skips': skips} if src.get('captions') else {}),
                **extra)


def resolve(src, t, back=0, exclude=None):
    require = bj.require
    require(type(t) in (int, float) and bj.number(t) and t >= 0,
            'time rule: the click time must be a finite number of seconds, 0 or more')
    require(type(back) is int and 0 <= back <= MAX_BACK,
            'step rule: back counts whole sentences before the clicked one (0 or more); forward never passes the click')
    if src.get('captions'):                          # one Mark clock: the snapshot's own Mark, never a finer time
        mark = src['captions']['mark_ms']
        require(math.floor(t * 1000 + 1e-6) == mark,
                f'mark rule: {t!r} s is not the Mark of these captions ({mark / 1000:g} s); Mark again')
        t = mark / 1000
    low, high = src['low'], src['high']
    require(t >= low, f'window rule: {t:.2f} s is before the window ({low:g}–{high:g} s)')
    require(t <= high, f'window rule: {t:.2f} s is after the window ({low:g}–{high:g} s)')
    words, units = sentences(src['doc']['turns'], low, high, _breaks(src))
    found = None
    for ui, unit in enumerate(units):
        for pos, g in enumerate(unit):
            if words[g][2][2] <= t:
                found = (ui, pos)
    require(found is not None, f'first-word rule: no whole word has finished by {t:.2f} s '
            f'(the first word in the window ends at {words[units[0][0]][2][2]:g} s)' if units else
            'first-word rule: the window has no whole words')
    ui, pos = found
    grace = (t - words[units[ui][0]][2][1] < GRACE_S and ui > 0 and words[units[ui - 1][-1]][2][2] <= t
             and not src.get('captions'))                                 # never on captions
    if grace:
        ui -= 1
        last = units[ui][-1]
    else:
        last = units[ui][pos]
    partial = last != units[ui][-1]
    require(ui - back >= 0, 'step rule: no earlier sentence in the window')
    us = ui - back                     # Back extends the start only; the end stays the clicked word
    out = _exclusions([] if exclude is None else exclude, units, us, ui, strict=False)
    return _span(src, words, units, us, units[us][0], last, out, time=t, back=back, grace=grace, partial=partial)


def check_span(src, first, last, mark_start_s, cutoff_s, exclude=None):
    """A selection sent for a job: a sentence start at or before the sentence holding `last`, up to `last`, times
    equal to the export's (the selection may reach back across sentences and voices). `exclude` lists the
    greyed-out sentences by their first words; each must be a sentence of the selection other than the clicked one."""
    require = bj.require
    require(type(first) is int and type(last) is int, 'span rule: first and last must be whole numbers')
    require(all(type(x) in (int, float) and bj.number(x) for x in (mark_start_s, cutoff_s)),
            'span rule: mark_start_s and cutoff_s must be finite numbers')
    words, units = sentences(src['doc']['turns'], src['low'], src['high'], _breaks(src))
    where = {g: (ui, pos) for ui, unit in enumerate(units) for pos, g in enumerate(unit)}
    require(first in where and last in where,
            f"window rule: the span must lie in whole words inside the window ({src['low']:g}–{src['high']:g} s)")
    (ui, pos), (uj, _) = where[first], where[last]
    require(pos == 0 and ui <= uj and first <= last,
            'span rule: the span must run from the start of a sentence to a word of that or a later sentence')
    require(words[first][2][1] == mark_start_s and words[last][2][2] == cutoff_s,
            'span rule: mark_start_s and cutoff_s differ from the export at these words')
    out = _exclusions([] if exclude is None else exclude, units, ui, uj, strict=True)
    return _span(src, words, units, ui, first, last, out)


def proposed_back(src, span, answer):
    """Map a proposal (host/propose.schema.json) for the anchor of `span` to whole sentences before it: the unique sentence start at
    or before the anchor, inside the window and at most PROPOSAL_LOOKBACK_S before the anchor's last word, whose
    words begin with start_words and whose prefix line carries start_time. Anything else is refused. The
    words are compared with the heard words only (the prefix rows, ending at the anchor's last word), never with
    words after it; the heard words are the renderer's own (heard()), so a word whose time overlaps the mark and
    ends after it is never among them."""
    require = bj.require
    require(isinstance(answer, dict), 'proposal rule: the answer is not a JSON object')
    st, sw, reason = answer.get('start_time'), answer.get('start_words'), answer.get('reason')
    require(isinstance(st, str) and CLOCK.fullmatch(st.strip('[]')) is not None,
            'proposal rule: start_time is not an mm:ss time')
    require(isinstance(sw, str) and PROPOSAL_WORDS[0] <= len(sw.split()) <= PROPOSAL_WORDS[1],
            f'proposal rule: start_words must be {PROPOSAL_WORDS[0]} to {PROPOSAL_WORDS[1]} words')
    require(isinstance(reason, str) and reason.strip() and '\n' not in reason.strip() and len(reason) <= 400,
            'proposal rule: reason must be one line of at most 400 characters')
    words, units = sentences(src['doc']['turns'], src['low'], src['high'], _breaks(src))
    ua = next(u for u, unit in enumerate(units) if span['anchor_first'] in unit)
    toks = sw.split()
    said = heard(src, span['last'])                                   # the prefix rows, in order
    first_of = {}                      # turn -> its first heard word, the clock of its prefix line
    for g in said:
        first_of.setdefault(words[g][0], words[g][2])
    at = {g: i for i, g in enumerate(said)}
    hits = [u for u in range(ua + 1) if units[u][0] in at
            and [words[g][2][0] for g in said[at[units[u][0]]:at[units[u][0]] + len(toks)]] == toks
            and bj.clock(first_of[words[units[u][0]][0]][1]) == st.strip('[]')]
    require(hits, 'proposal rule: no sentence start up to the mark has these words on that line')
    require(len(hits) == 1, 'proposal rule: the proposed start is ambiguous')
    start = words[units[hits[0]][0]][2][1]
    require(span['cutoff_s'] - start <= PROPOSAL_LOOKBACK_S,
            f'proposal rule: the proposed start is more than {PROPOSAL_LOOKBACK_S} s before the mark')
    return ua - hits[0]


def skips_between(src, t0, t1):
    """The typed gaps between turns t0 and t1 of a caption source (none for an export or the same turn); in
    order, several between two turns when the cause changed."""
    return [g for g in src['captions']['gaps'] if t0 <= g['after'] < t1] if src.get('captions') and t1 > t0 else []


def span_prefix(src, span):
    """Render the prefix for a checked span with the clip's own renderer; the digest is computed, not approved.
    The prefix is the anchor's (the clicked sentence), whatever the selection's start."""
    turns = src['doc']['turns']
    words = [(i, j) for i, t in enumerate(turns) for j, _ in enumerate(t['words'])]
    ti, last_j = words[span['last']]
    if src.get('captions'):                                # one line per heard stretch, a line for each gap
        import captions as caption_source
        pos = heard(src, span['last'])
        bj.require(pos and pos[-1] == span['last'] and words[pos[-1]][0] == ti,
                   'span rule: rendered turn differs from the selected turn')
        txt = caption_source.render_prefix(src, span, pos)
        return txt, hashlib.sha256(txt.encode('utf-8')).hexdigest()
    if src['legacy']:
        try:
            txt, got = bj._legacy_prefix(turns, span['anchor_start_s'], span['cutoff_s'])
        except AssertionError as e:
            raise ValueError(f'legacy rule: {e}') from None
        kept = [w for w in turns[ti]['words'] if w[2] <= span['cutoff_s']]        # the strict cut-off
        bj.require(got == ti and kept == turns[ti]['words'][:last_j + 1],
                   'legacy rule: the renderer without a window cannot end exactly at this word')
    else:
        txt, got = bj.build_prefix(turns, span['anchor_start_s'], span['cutoff_s'], window_start_s=src['low'],
                                   window_end_s=src['high'], D=src['doc']['D'], speaker=span['speaker_label'],
                                   marked_words=span['words'])
        bj.require(got == ti, 'span rule: rendered turn differs from the selected turn')
    return txt, hashlib.sha256(txt.encode('utf-8')).hexdigest()


def span_mark(src, span):
    mark = dict(id=f"span-{span['first']}-{span['last']}", clip=src['clip'], cast=src['cast'],
                mark_time=span['mark_time'], speaker=span['speaker_label'], marked_words=span['words'],
                mark_start_s=span['anchor_start_s'], cutoff_s=span['cutoff_s'])
    if not src['legacy']:
        mark.update(window_start_s=src['low'], window_end_s=src['high'])
    return mark


def build_span_job(src, span, job_dir, speaker=None, cleanup=None):
    txt, digest = span_prefix(src, span)
    extra = None
    if src.get('captions'):                    # what the job's captions were, from the host's own admission
        m = src['captions']
        extra = {'cast_note': 'captions carry no speakers: refer to whoever spoke only as captions.speaker.ref',
                 'captions': {'snapshot_digest': m['digest'], 'snapshot_id': m['id'], 'mark_ms': m['mark_ms'],
                              'track': m['track'], 'language': m['language'], 'timing': m['timing'],   # the language record
                              'margin_ms': m['margin_ms'], 'heard_from_ms': m['heard_from_ms'], 'limited': m['limited'],
                              'passage_skips': span['passage_skips'], 'speaker': speaker, 'cleanup': cleanup}}
        if isinstance(cleanup, dict) and cleanup.get('state') == 'pending':     # its only evidence
            import cleanup as clean
            extra['captions']['cleanup_input'] = {'fragments': clean.fragments(src, span), 'title': m['title']}
    return bj.write_job(span_mark(src, span), txt, digest, src['turns_file'], job_dir,
                        bj.JOB_MD_CAPTIONS if src.get('captions') else bj.JOB_MD_SPAN,
                        passage=[{k: p[k] for k in ('speaker_label', 'inferred', 'time', 'words')} for p in span['passage']],
                        exclude=span.get('exclude') or None, passage_words=span['passage_words'],
                        passage_gaps=list(span.get('passage_gaps') or []),    # recorded even when there is none
                        transcript_source=src.get('source_line'), extra=extra)


if __name__ == '__main__':
    try:
        a = sys.argv[1:]
        print(json.dumps(resolve(source(a[0]), float(a[1]), int(a[2]) if len(a) > 2 else 0), ensure_ascii=False))
    except (ValueError, IndexError) as e:
        raise SystemExit(mask(str(e)))              # never echoes a submitted value unmasked
