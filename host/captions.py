#!/usr/bin/env python3
"""On-screen captions as a transcript. The overlay records the captions the watch page's own player draws while the
video plays and, at Mark, freezes the words heard by then into a snapshot (extension/captions.js). That snapshot is the
only caption input: it comes with each preview (resolve) and with Send, in the message itself; the host keeps no
caption file of its own before Send and fetches nothing.

The snapshot (version 2; all times whole milliseconds of the player's clock):
  {"v": 2, "id": 16 hex (one per Mark), "video_id": V, "mark_ms": M, "limited": [what was cut, LIMITS order],
   "title": text, "track": {"name": text, "type": "creator"|"auto-generated"|"named"|"translated"|"not named"},
   "segments": [{"from_ms", "to_ms", "blocks": [{"t_ms": block first shown, "words": [[token, estimated start], ...]}]}],
   "gaps": [{"from_ms", "to_ms", "reason": "skipped"|"captions off"|"timing not known"}]}   (one or more between two
   segments, in order, each with its own cause)
admit() checks every rule again with integers (estimated start + MARGIN_MS <= the segment's end and the Mark; starts
never go back; at most MAX_WORDS words and MAX_BYTES bytes; every block's shape before any is read, so a malformed
block is refused by name), then builds the export the bridge reads, in memory: one turn per heard segment, every voice
"–" (captions carry no speakers), each word [token, start, start + 1 s, false] (the end is the time by which the word
counts as heard, not a measured end). Its digest (sha256 of the canonical JSON) binds the preview to Send: Send must
name the digest its preview returned. A token may hold any character but whitespace, control characters and lone
surrogates (the overlay turns those into a space and removes format characters other than U+200C and U+200D, but the
host never trusts the overlay). Captions mostly in a script written without spaces between words are refused
(spaceless()). "limited" lists what the overlay cut (LIMITS), and the prefix head, the preview and the card say it.
render_prefix() writes the agent's transcript: a header line, one line per caption block with the estimated start of
its first word sent, and between two segments a line naming each stretch not heard, which is never dialogue and never
joins two lines.
track_kind(name, english) is the one naming rule (the overlay's kind() is the same): "" not named; ">>" translated
(refused, whatever "type" says); a name ending " (auto-generated)" or " (automatisch erzeugt)" auto-generated; any other
name the uploader's ("creator") when the notice was read with an English interface, else "named" (named, not
classified). The host cannot see the interface, so a type is admitted when the rule gives it for that name with either
interface, and is never upgraded. The job's language record is the player's name for the track only for an uploader
track or an English "(auto-generated)" name; otherwise the card agent names it. source_line() is the one place the
Transcript line is made, one plain sentence per state (lib.js transcriptLine() says the same words). The rule for exact
speaker references lives in the skill's check_card.speaker_problems.
"""
import bisect
import hashlib
import json
import re
import unicodedata

import build_job as bj

MARGIN_MS = 1000                  # heard when the estimated start + 1 s is at or before the Mark
MAX_BYTES = 512 * 1024            # a snapshot's canonical JSON, at most (a native message is at most 1 MiB)
MAX_WORDS = 6000                  # words in one snapshot (the overlay keeps the latest 6,000)
MAX_BLOCKS = 6000
MAX_SEGMENTS = 500
MAX_MS = 24 * 3600 * 1000
TOKEN_MAX = 200
TITLE_MAX = 300
NAME_MAX = 64                     # a speaker name the viewer sets
VOICE = '\u2013'                  # every caption line's label: no voice is known
ID = re.compile(r'[0-9a-f]{16}')
SNAPSHOT = 2                      # the snapshot version of this build
TYPES = ('creator', 'auto-generated', 'translated', 'named', 'not named')   # "named" added
AUTO = ' (auto-generated)'                      # the English form: only this one gives the player's language name
AUTOS = (AUTO, ' (automatisch erzeugt)')         # the forms seen; the overlay's AUTO
REASONS = ('skipped', 'captions off', 'timing not known')
KEYS = {'v', 'id', 'video_id', 'mark_ms', 'limited', 'track', 'title', 'segments', 'gaps'}
LIMITS = {                        # what the overlay cut, in this order, and how every surface says it
    'words': 'earlier captions are not included: a Mark keeps at most the last 6,000 words heard',
    'bytes': 'earlier captions are not included: a Mark sends at most 480,000 bytes of captions',
    'blocks': 'the oldest caption blocks of this video were dropped: the recorder keeps at most 20,000 blocks per video',
    'token': 'a caption word longer than 200 characters was cut to its first 200'}
# scripts written without spaces between words (Thai, Lao, Tibetan, Myanmar, Khmer, Hiragana and Katakana, Han)
SPACELESS = ((0x0E00, 0x0EFF), (0x0F00, 0x0FFF), (0x1000, 0x109F), (0x1780, 0x17FF), (0x3040, 0x30FF), (0x31F0, 0x31FF),
             (0x3400, 0x4DBF), (0x4E00, 0x9FFF), (0xA9E0, 0xA9FF), (0xAA60, 0xAA7F), (0xF900, 0xFAFF), (0xFF66, 0xFF9F),
             (0x20000, 0x323AF))
SUBTITLES = "If these are subtitles in another language than the speech, the quotes are the subtitler's words."
CAST = 'not known: YouTube captions carry no speakers'
SPEAKER_REF = 'the speaker of this passage'      # how a card refers to whoever spoke, unless the viewer set a name


def require(ok, why):
    bj.require(ok, f'captions rule: {why}')


def canonical(snap):
    return json.dumps(snap, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8')


def digest(snap):
    return hashlib.sha256(canonical(snap)).hexdigest()


def _int(x, lo=0, hi=MAX_MS):
    return type(x) is int and lo <= x <= hi


def _text(x, limit, empty=True, spaces=True):
    """Plain text: no control character, lone surrogate or line separator (and no whitespace at all for a token);
    any other character is allowed, so one unusual character never refuses a whole Mark."""
    return (isinstance(x, str) and len(x) <= limit and (empty or x != '')
            and not any(unicodedata.category(c) in ('Cc', 'Cs', 'Zl', 'Zp') or (not spaces and c.isspace()) for c in x))


def track_kind(name, english):
    """The track type a name means, read with an English interface or not; the overlay's kind()
    is the same rule."""
    if name == '':
        return 'not named'
    if '>>' in name:
        return 'translated'
    if any(name.endswith(a) and len(name) > len(a) for a in AUTOS):
        return 'auto-generated'
    return 'creator' if english else 'named'


def language(track):
    """The job's language record: the player's name for the track when the notice was read in English
    (an uploader track, or a name ending " (auto-generated)"), else left to the card agent."""
    t, n = track['type'], track['name']
    if t == 'creator':
        return {'source': 'player', 'name': n}
    if t == 'auto-generated' and n.endswith(AUTO):
        return {'source': 'player', 'name': n[:-len(AUTO)]}
    return {'source': 'model'}


def language_lines(record, field):
    """The card's Language line from the host's record (and the card's caption_language when the player
    named no track), with the subtitle sentence when the player named it."""
    if not isinstance(record, dict):
        return {}
    if record.get('source') == 'player' and isinstance(record.get('name'), str):
        return {'language': f"Language: {record['name']} (named by the player)", 'subtitles': SUBTITLES}
    if isinstance(field, str) and field and field.lower() != 'not identified':      # any case
        return {'language': f'Language: {field} (identified by the model from the captions)'}
    return {'language': 'Language: not identified by the model'}


def limit_texts(limited):
    """What the overlay cut, one plain sentence each, in LIMITS order."""
    return [LIMITS[x][0].upper() + LIMITS[x][1:] + '.' for x in LIMITS if isinstance(limited, list) and x in limited]


def spaceless(segs):
    """(letters in those scripts, letters) over every token of the snapshot (characters whose Unicode category is
    a letter, L*). The snapshot is refused when the first is more than half of the second."""
    inside = letters = 0
    for s in segs:
        for b in s['blocks']:
            for w in b['words']:
                for c in w[0]:
                    if unicodedata.category(c).startswith('L'):
                        letters += 1
                        inside += any(a <= ord(c) <= z for a, z in SPACELESS)
    return inside, letters


def clock(ms):
    return bj.clock(ms / 1000)


def gap_text(g):
    """The marker a typed gap shows as, everywhere (prefix, preview, job, card, Copy)."""
    a, b = clock(g['from_ms']), clock(g['to_ms'])
    if g['reason'] == 'skipped':
        return f'[skipped {a}\u2013{b}]'
    if g['reason'] == 'captions off':
        return f'[captions off {a}\u2013{b}]'
    return f'[left out {a}\u2013{b}: caption timing not known]'


def admit(video, snap):
    """The source for a caption snapshot (the shape click.source returns), or ValueError naming the rule. Nothing is
    written and nothing is fetched."""
    require(not (isinstance(snap, dict) and ('english' in snap or snap.get('v') == 1)),
            'these captions come from an older version of the extension: reload it on chrome://extensions, reload the '
            'YouTube page, then Mark again')
    require(isinstance(snap, dict) and set(snap) == KEYS, 'the captions sent are not a snapshot of this build')
    try:
        raw = canonical(snap)
    except (TypeError, ValueError):
        raise ValueError('captions rule: the captions sent are not plain JSON') from None
    require(len(raw) <= MAX_BYTES, f'the captions sent are {len(raw)} bytes, more than {MAX_BYTES}; Mark again')
    require(snap['v'] == SNAPSHOT and type(snap['v']) is int, 'unknown snapshot version')
    require(isinstance(snap['id'], str) and ID.fullmatch(snap['id']) is not None, 'the snapshot has no valid id')
    require(snap['video_id'] == video, 'the captions sent belong to another video')
    M = snap['mark_ms']
    require(_int(M, MARGIN_MS), 'the Mark time is not a whole number of milliseconds in range')
    lim = snap['limited']
    require(isinstance(lim, list) and lim == [x for x in LIMITS if x in lim] and len(set(lim)) == len(lim),
            'limited must list what the overlay cut (words, bytes, blocks, token), each once, in that order')
    tr = snap['track']
    require(isinstance(tr, dict) and set(tr) == {'name', 'type'} and _text(tr['name'], 80) and tr['type'] in TYPES,
            'the caption track is not described')
    require(track_kind(tr['name'], False) != 'translated',             # by the name, whatever "type" says
            f"captions mode refuses captions YouTube translated ({tr['name']}): those words are YouTube's translation, "
            'not what was said; choose the captions in the spoken language')
    require(tr['type'] in (track_kind(tr['name'], True), track_kind(tr['name'], False)),    # never upgraded
            'the caption track type does not follow from its name')
    require(_text(snap['title'], TITLE_MAX), 'the title is not plain text of at most 300 characters')
    segs, gaps = snap['segments'], snap['gaps']
    require(isinstance(segs, list) and 1 <= len(segs) <= MAX_SEGMENTS, 'no captions were heard up to the Mark')
    require(isinstance(gaps, list) and len(gaps) >= len(segs) - 1 and (gaps or len(segs) == 1),
            'gaps must lie between the segments')
    words, blocks, last_e, prev_to = 0, 0, -1, -1
    for k, s in enumerate(segs):
        require(isinstance(s, dict) and set(s) == {'from_ms', 'to_ms', 'blocks'} and _int(s['from_ms'])
                and _int(s['to_ms']) and s['from_ms'] <= s['to_ms'] <= M and s['from_ms'] >= prev_to,
                f'segment {k} is not a stretch before the Mark, after the one before it')
        prev_to = s['to_ms']
        bs = s['blocks']
        require(isinstance(bs, list) and bs, f'segment {k} has no blocks')
        for i, b in enumerate(bs):                  # every block's shape first, so the look-ahead below is safe
            require(isinstance(b, dict) and set(b) == {'t_ms', 'words'} and _int(b['t_ms'])
                    and s['from_ms'] <= b['t_ms'] <= s['to_ms'] and (i == 0 or b['t_ms'] > bs[i - 1]['t_ms']),
                    f'segment {k} block {i} is not inside its segment, after the one before it')
        for i, b in enumerate(bs):
            nxt = bs[i + 1]['t_ms'] if i + 1 < len(bs) else None
            ws = b['words']
            require(isinstance(ws, list) and ws, f'segment {k} block {i} has no words')
            for w in ws:
                require(isinstance(w, list) and len(w) == 2 and _text(w[0], TOKEN_MAX, empty=False, spaces=False)
                        and _int(w[1]), f'segment {k} block {i}: a word is not [token, start]')
                e = w[1]
                require(e >= b['t_ms'] and e >= last_e and (nxt is None or e <= nxt),
                        f'segment {k} block {i}: word starts go back or pass the next block')
                require(e + MARGIN_MS <= s['to_ms'] and e + MARGIN_MS <= M,
                        f'segment {k} block {i}: a word is not heard by the end of its stretch and the Mark')
                last_e = e
            words += len(ws)
            blocks += 1
    require(words <= MAX_WORDS and blocks <= MAX_BLOCKS, f'more than {MAX_WORDS} words or {MAX_BLOCKS} blocks')
    inside, letters = spaceless(segs)
    require(2 * inside <= letters, 'these captions are mostly in a script written without spaces between words (Chinese, '
            'Japanese, Thai, Lao, Khmer, Myanmar or Tibetan); this build counts words, and estimates when each was said, by '
            'the spaces between them, so it cannot use them')
    # between segments k and k + 1, one or more gaps in order, from the one's end to the other's start, each with
    # its own cause; two neighbours never share a cause; only a lone gap may be empty (touching segments).
    after, k, at, prev = [], 0, segs[0]['to_ms'] if segs else 0, None
    for i, g in enumerate(gaps):
        require(isinstance(g, dict) and set(g) == {'from_ms', 'to_ms', 'reason'} and g['reason'] in REASONS
                and _int(g['from_ms']) and _int(g['to_ms']) and k + 1 < len(segs) and g['from_ms'] == at
                and g['to_ms'] <= segs[k + 1]['from_ms'] and (g['to_ms'] > g['from_ms'] or (
                    prev is None and g['to_ms'] == segs[k + 1]['from_ms'])) and g['reason'] != prev,
                f'gap {i} does not lie between segments {k} and {k + 1}, after the gap before it')
        after.append(k)
        at, prev = g['to_ms'], g['reason']
        if at == segs[k + 1]['from_ms']:
            k, prev = k + 1, None
            at = segs[k]['to_ms']
    require(k == len(segs) - 1, 'the gaps do not reach from each segment to the next')
    turns = []
    for k, s in enumerate(segs):
        rows = [[w[0], w[1] / 1000, (w[1] + MARGIN_MS) / 1000, False] for b in s['blocks'] for w in b['words']]
        turns.append({'speaker': VOICE, 'inferred': False, 'start': rows[0][1], 'end': rows[-1][2],
                      'text': ' '.join(r[0] for r in rows), 'n': len(rows), 'i': k, 'words': rows})
    doc = bj.admit_doc({'id': video, 'cast': {'count': None, 'source': CAST}, 'D': M / 1000, 'turns': turns})
    blockmap = [(k, b['t_ms'], len(b['words'])) for k, s in enumerate(segs) for b in s['blocks']]
    breaks, n = [], 0
    for _, _, size in blockmap:                   # the flat index of each block's last word (click.sentences)
        n += size
        breaks.append(n - 1)
    meta = {'digest': hashlib.sha256(raw).hexdigest(), 'id': snap['id'], 'mark_ms': M, 'limited': snap['limited'],
            'track': dict(tr), 'language': language(tr),
            'gaps': [dict(g, text=gap_text(g), after=k) for g, k in zip(gaps, after)],
            'heard_from_ms': segs[0]['from_ms'], 'blocks': blockmap, 'breaks': breaks, 'title': snap['title'],
            'timing': 'estimated', 'margin_ms': MARGIN_MS}
    return dict(clip=video, doc=doc, turns_file=None, low=0, high=M / 1000, cast=bj.admit_cast(CAST), legacy=False,
                source_line=source_line(meta), captions=meta)


TRANSLATION = ("YouTube can apply auto-translate without saying so; if it did, the quotes are YouTube's translation, "
               "not the speaker's words.")    # YouTube may keep auto-translate on without a notice


def track_sentence(track):
    """What the captions are, in plain words, for each state of the track (word for word as specified); the one
    place it is made (lib.js transcriptLine() says exactly the same). A translated track never reaches a card."""
    t = track.get('type') if isinstance(track, dict) else None
    n = track.get('name') if isinstance(track, dict) and isinstance(track.get('name'), str) else ''
    if t == 'creator':
        return f"Captions from the uploader (\"{n}\"); they may be the uploader's translation, not the words spoken."
    if t == 'auto-generated':
        return f"YouTube's automatic captions (\"{n}\"; none from the uploader were used); words may be misheard."
    if t == 'named':
        return (f'Captions as shown; the player named the track \"{n}\", which this extension cannot classify. '
                + TRANSLATION)
    return ("Captions as shown; the player did not say whether they are the uploader's, YouTube's automatic captions "
            "or YouTube's auto-translation. " + TRANSLATION)


def source_line(meta):
    """The Transcript line of a caption job, from the host's record of the track. Timing and speakers
    have their own lines on the card."""
    return 'Transcript: ' + track_sentence(meta.get('track') if isinstance(meta, dict) else None)


def render_prefix(src, span, positions):
    """The agent's transcript for a caption selection ending at span['last']: positions are the flat indices of the
    words heard (click.heard), in order. One line per caption block, its clock the start of its first word
    sent; a gap line between two segments (every one, in order)."""
    turns = src['doc']['turns']
    flat = [(i, j) for i, t in enumerate(turns) for j, _ in enumerate(t['words'])]
    meta = src['captions']
    starts, n = [], 0                                  # the flat index of each block's first word (meta['blocks'])
    for _, _, size in meta['blocks']:
        starts.append(n)
        n += size
    first = turns[flat[positions[0]][0]]['words'][flat[positions[0]][1]][1]
    cut = ''.join(f'; {LIMITS[x]}' for x in LIMITS if x in meta['limited'])          # what the overlay cut
    head = (f'{track_sentence(meta["track"])} Caption timing estimated, not checked by ear; no speakers (every '
            f'line is \u00ab{VOICE}\u00bb). Captions heard from {bj.clock(first)}{cut}. Each line is one caption block '
            'with its estimated time. A line in square brackets without a voice marks a stretch not heard as captions: '
            'never join the words on its two sides.')
    lines, row, prev, block = [head], [], None, None
    for p in positions:
        ti, j = flat[p]
        w = turns[ti]['words'][j]
        b = bisect.bisect_right(starts, p) - 1
        if b != block:
            if row:
                lines.append(' '.join(row))
            if prev is not None and ti != prev:
                lines += [g['text'] for g in meta['gaps'] if prev <= g['after'] < ti]    # every one, in order
            row, prev, block = [f'[{bj.clock(w[1])}] \u00ab{turns[ti]["speaker"]}\u00bb:'], ti, b
        row.append(w[0])
    lines.append(' '.join(row))
    return '\n'.join(lines)


def speaker(viewer, span):
    """The speaker record for a caption job. Without a viewer-set name: nobody is named. With one: it must name
    exactly this selection (first, last, greyed-out sentences); the name is plain text, masked."""
    if viewer is None:
        return {'set_by': 'nobody', 'ref': SPEAKER_REF,
                'line': 'Speaker: not identified (captions carry no speakers); said in this passage.'}
    require(isinstance(viewer, dict) and set(viewer) == {'name', 'first', 'last', 'exclude'},
            'speaker rule: the speaker set by the viewer is not described')
    name = viewer['name']
    bj.require(isinstance(name, str) and 0 < len(name) <= NAME_MAX and name.strip() == name and name.isprintable()
               and '\u00ab' not in name and '\u00bb' not in name and '(' not in name and ')' not in name,
               f'speaker rule: a speaker name is plain text, 1 to {NAME_MAX} characters, without brackets')
    bj.require((viewer['first'], viewer['last'], viewer['exclude']) == (span['first'], span['last'], span['exclude']),
               'speaker rule: the speaker was set for another selection; set it again for this one')
    from live_check import mask
    name = mask(name)
    return {'set_by': 'the viewer', 'name': name, 'ref': f'{name} (speaker set by the viewer)',
            'line': f'Speaker: {name} (speaker set by the viewer, for this selection only).'}


# speaker_problems moved to the skill's check_card.py, so that the card agent's self-check
# and the host's final check (live_check runs check_card.check on its own record) apply one rule.
