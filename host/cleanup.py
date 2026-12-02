#!/usr/bin/env python3
"""Sparse caption clean-up: built, tested offline, and shipped OFF.

The harness's "cleanup" command (host/harnesses.json, under the card entry) is off while it has a non-blank off_reason;
this version ships it with "off until it is shown that the clean-up run cannot use tools". While off, a caption card is
built from the raw captions and says so (job.json captions.cleanup = {"state": "off", "reason": ...}).
When a later version turns it on, it runs at most once per job, after Send and before the card, in the card's
worker, under the same read boundary and event-log audit as the passage proposal (bridge.propose_problem,
bridge.tool_calls). Its only evidence is the selected raw caption fragments (one line per caption block, the words the
viewer sent, greyed-out sentences left out) and the bounded title; its prompt is host/cleanup.md and its answer schema
host/cleanup.schema.json.

apply() is mechanical: the event log must show a finished turn, a message and no tool call; the answer must
match the schema exactly; more proposed edits than CAP_PER_100 per 100 raw words (as tok() counts words) applies
none; within the cap each edit is checked on its own against the immutable raw text (its block named by
a label that is unique among the fragments; the original 1-4 words, found exactly once in that block at word
boundaries; the correction 1-4 words, different; no overlap with another edit kept in that block) and a rejected edit
never changes another. The raw captions stay authoritative: quotes are checked against the raw prefix, never the
corrected text; the fixes are a reading aid shown beside the raw words ("Epstein (captions: "Ipsy")").
"""
import hashlib
import json
import pathlib
import re

HERE = pathlib.Path(__file__).resolve().parent
PROMPT_SHA256 = '246ec1a273548318bb0e4f7f6eecf68c6c6a5889a347837505922a4227ebc6fd'
SCHEMA_SHA256 = '0a43872f247f8ebbe61bb4dedd0c647d646473d50c201ecf81640a43f0d17847'
CAP_PER_100 = 3
MAX_WORDS = 4
TITLE_MAX = 300
OFF = 'off until it is shown that the clean-up run cannot use tools'
FIELDS = ('block_t', 'original', 'corrected', 'evidence')
tok = lambda s: re.findall(r"[a-z0-9']+", s.lower())


def prompt_template():
    raw = (HERE / 'cleanup.md').read_bytes()
    if hashlib.sha256(raw).hexdigest() != PROMPT_SHA256:
        raise ValueError('clean-up rule: host/cleanup.md is not the tested prompt')
    return raw.decode('utf-8')


def schema_bytes():
    raw = (HERE / 'cleanup.schema.json').read_bytes()
    if hashlib.sha256(raw).hexdigest() != SCHEMA_SHA256:
        raise ValueError('clean-up rule: host/cleanup.schema.json is not the tested schema')
    return raw


def label(t):
    """A block's label: its first-shown player time, one decimal."""
    return f'{t:.1f}'


def fragments(src, span):
    """The selected raw caption fragments of a caption job: per caption block, the words of the passage sent (greyed-
    out sentences and the unselected background left out), in order: [{"t": seconds, "text": words}]."""
    meta = src['captions']
    sent = {g for s in span['sentences'] if not s['excluded'] for g in range(s['first'], s['last'] + 1)}
    out, g = [], 0
    turns = src['doc']['turns']
    flat = [w for t in turns for w in t['words']]
    for _, t_ms, n in meta['blocks']:
        words = [flat[i][0] for i in range(g, g + n) if i in sent and span['first'] <= i <= span['last']]
        g += n
        if words:
            out.append({'t': t_ms / 1000, 'text': ' '.join(words)})
    return out


def prompt(frags, title):
    """The clean-up prompt for these fragments: the tested template, the title as data, one line per block."""
    passage = ''.join(f'[{label(f["t"])}] {f["text"].replace(" / ", " ")}\n' for f in frags)
    title = ' '.join(str(title or '').split())[:TITLE_MAX]
    return prompt_template().replace('{title}', title, 1).replace('{passage}', passage, 1)


def _span_of(text, original):
    """The one place `original` occurs in `text` at word boundaries, or None (not found, found twice, or only inside
    another word)."""
    hits = [m.start() for m in re.finditer(re.escape(original), text)]
    ok = [i for i in hits if (i == 0 or not text[i - 1].isalnum()) and
          (i + len(original) == len(text) or not text[i + len(original)].isalnum())]
    return (ok[0], ok[0] + len(original)) if len(hits) == 1 and len(ok) == 1 else None


def apply(frags, answer, events):
    """The clean-up result for these fragments: {"state": "applied" | "none" | "refused", "reason", "fixes":
    [{"block_t", "original", "corrected"}], "rejected": [{"block_t", "original", "reason"}], "texts": [fixed text per
    fragment]}. `answer` is the parsed answer (or None), `events` the event log bytes (or None)."""
    import bridge
    raw_texts = [f['text'] for f in frags]
    out = {'state': 'refused', 'reason': None, 'fixes': [], 'rejected': [], 'texts': list(raw_texts)}
    calls, why = bridge.tool_calls(events)
    if why:
        return dict(out, reason=f'the event log cannot show that no tool was called ({why})')
    if calls:
        return dict(out, reason=f'the clean-up run made a tool call ({", ".join(calls)})')
    if not (isinstance(answer, dict) and set(answer) == {'corrections'} and isinstance(answer['corrections'], list)
            and all(isinstance(c, dict) and set(c) == set(FIELDS) and all(isinstance(c[k], str) for k in FIELDS)
                    for c in answer['corrections'])):
        return dict(out, reason='the answer does not match the clean-up schema')
    cs = answer['corrections']
    words = sum(len(tok(t)) for t in raw_texts)
    if len(cs) * 100 > CAP_PER_100 * words:
        return dict(out, reason=f'{len(cs)} corrections for {words} words is more than {CAP_PER_100} per 100: none applied')
    if not cs:
        return dict(out, state='none', reason='no correction proposed')
    labels = [label(f['t']) for f in frags]
    kept = {}
    for c in cs:
        b, o, n = c['block_t'].strip(), c['original'], c['corrected']
        def no(reason):
            out['rejected'].append({'block_t': b, 'original': o, 'reason': reason})
        if labels.count(b) != 1:
            no('the block is not one block of the selection'); continue
        k = labels.index(b)
        if not (1 <= len(o.split()) <= MAX_WORDS and 1 <= len(n.split()) <= MAX_WORDS and o == o.strip()
                and n == n.strip() and o != n and n.isprintable()):
            no(f'original and correction must be 1 to {MAX_WORDS} words and differ'); continue
        at = _span_of(raw_texts[k], o)
        if at is None:
            no('the original is not found exactly once, as whole words, in that block'); continue
        if any(a < at[1] and at[0] < z for a, z, _, _ in kept.get(k, [])):
            no('it overlaps another correction in that block'); continue
        kept.setdefault(k, []).append((at[0], at[1], o, n))
    for k, edits in kept.items():
        t = raw_texts[k]
        for a, z, o, n in sorted(edits, reverse=True):          # from the end: offsets into the raw text stay valid
            t = t[:a] + n + t[z:]
        out['texts'][k] = t
    out['fixes'] = [{'block_t': labels[k], 'original': o, 'corrected': n}
                    for k in sorted(kept) for a, z, o, n in sorted(kept[k])]
    if not out['fixes']:
        return dict(out, state='none', reason='no proposed correction could be applied')
    return dict(out, state='applied', reason=None)


def shown(fix):
    """How a fix shows on the card and in Copy, beside the raw words: corrected (captions: "original")."""
    return f'{fix["corrected"]} (captions: \u201c{fix["original"]}\u201d)'


def statement(cleanup):
    """The line the card, the panel and Copy show about clean-up, from the host's record."""
    if not isinstance(cleanup, dict) or cleanup.get('state') in (None, 'off'):
        why = cleanup.get('reason') if isinstance(cleanup, dict) else None
        return f'Clean-up: off ({why or "not run"}); the card uses the raw captions.'
    if cleanup['state'] == 'applied':
        return ('Clean-up: ' + '; '.join(shown(f) for f in cleanup['fixes'])
                + ' (a reading aid only: quotes are the raw captions).')
    return f'Clean-up: none applied ({cleanup.get("reason") or "no correction"}); the card uses the raw captions.'


def state_for(entry, problem):
    """What Send records for an entry's clean-up: off with the reason (no command, or the command's off_reason or
    read-boundary problem, `problem`), else pending (the worker runs it once, before the card)."""
    c = entry.get('cleanup') if isinstance(entry, dict) else None
    if not (isinstance(c, dict) and isinstance(c.get('cmd'), list) and c['cmd']
            and all(isinstance(x, str) for x in c['cmd'])):
        return {'state': 'off', 'reason': 'this harness has no clean-up command'}
    why = problem(c)
    return {'state': 'off', 'reason': why} if why else {'state': 'pending', 'reason': None}
