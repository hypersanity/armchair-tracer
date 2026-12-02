// Armchair Tracer overlay: pure helpers shared by content.js and the offline tests.
// Card text is untrusted: it is only ever added as text nodes; only http(s) URLs become links.
// the transcript's source line on the preview, the card and Copy.
// a stretch not heard as captions shows as its own marker between two heard runs, in the preview
// (grey, italic, never a sentence and never clickable), on the card and in Copy, and differs from a greyed-out
// sentence and from a "[\u2026]"; a caption card shows the speaker line, the timing statement and the clean-up
// line the host recorded; captionLines says what Send gives the agent's provider and what is stored.
// a caption preview names the language the player named, or says that the player named no track
// (track names are read only while YouTube's interface is in English) and that the card agent names it; a caption card
// shows the host's Language line, and the subtitle sentence when the player named the track; every limit the
// overlay reached is said in the preview and on the card; restartText says when a new caption history began.
// transcriptLine() is the overlay twin of the host's captions.source_line (the same words for each state
// of the track); a caption preview shows it, and says when a track is named at all (CC switched on, or a track chosen
// in the subtitles menu, while the tab records; with CC left on from before, nothing is named). A claim's verdict
// line says, from the host's per-claim counts (live_counts, never this panel's possibly shortened source list), how
// many of its sources were not found on the live page, were on a page that could not be read, or were not checked
// live; the Host check line lists those claims by number. The card's provenance
// line (made_with.line, made by the host) closes the card in the panel and in Copy.
// when Chrome cannot reach the bridge (the service worker's bridge: "unreachable") the panel says in one
// sentence what is missing and the one command to run, from the repository folder, with Chrome's own words in a
// smaller line; a tab whose extension was reloaded says to reload the tab; when Codex is not set up the panel names
// the folder and the command (config's install). A stopped card, a card whose worker stopped while its agent runs,
// Stop's replies, the cards list and the third-card warning have their own lines; a reopened card is shown as it was
// recorded, with the version that made it. The auto-translate sentence; the preview of a caption
// Mark says the timing is estimated; a notice the extension could not read restarts the history and says so.
// the card shows the host's warning when the extension that recorded the captions is not the host's version.
// VERSION is this panel's own version, written here (a test ties it to the manifest and to the service
// worker's WORKER); olderText() is the plain sentence when the service worker answers with another version or none,
// naming only the steps seen to work in a live run; clockText() follows the host's one clock rule (MM:SS below one hour, H:MM:SS
// from one hour on); a harness that is set up but not switched on has its own line; the third-card warning
// names the plan of the harness; the caption explainer names the model and effort Send uses.
// a harness that is set up but not offered is named by its product name (Claude Code) and
// says it is not offered in this version, with the host's reason (what its escape test found); nothing asks the viewer to
// run a test.
// the product is Armchair Tracer in every text the panel shows; a card or record made before the rename
// keeps the name it was made with (made_with.name, absent before 0.8); a harness that is off is named by its
// product name (Codex, Claude Code), never in lower case.
(function (root) {
  'use strict';
  const VERSION = '0.8';
  const VIDEO_ID = /^[A-Za-z0-9_-]{11}$/;
  const LIVE = {found: 'found on the live page', missing: 'NOT found on the live page',
    unconfirmed: 'unconfirmed (page could not be read)', unknown: 'live check unknown'};
  const BUDGET = 'check budget ran out';              // shown as "unconfirmed (check budget ran out)"
  const NO_TEXT = 'no readable text';                 // shown as "unconfirmed (no readable text ...)"
  const GAP = '[\u2026]';                             // where greyed-out sentences leave a gap in the passage sent
  const CHUNK = 'border-left:2px solid #bbb;padding-left:4px';   // the bar in front of every sentence chunk
  const ADDED = 'background:#fff2a8';                 // the chunk Back has just added, for a moment
  const LEAVING = 'color:#bbb;border-left:2px solid #ddd;padding-left:4px';   // the chunk Forward has just removed
  const SKIP = 'margin:4px 0;color:#777;font-style:italic;border-left:2px dashed #bbb;padding-left:4px';
  const LIMITS = {                                   // as the host's captions.LIMITS says them
    words: 'Earlier captions are not included: a Mark keeps at most the last 6,000 words heard.',
    bytes: 'Earlier captions are not included: a Mark sends at most 480,000 bytes of captions.',
    blocks: 'The oldest caption blocks of this video were dropped: the recorder keeps at most 20,000 blocks per video.',
    token: 'A caption word longer than 200 characters was cut to its first 200.'};
  const UNNAMED = 'Language: the card agent will name the language from the captions.';
  const NAMING = 'A caption track is named only when you switch CC on, or choose a track in the subtitles menu, while '
    + 'this tab is open; with CC left on from before, nothing names it.';     // both conditions
  const TRANSLATION = 'YouTube can apply auto-translate without saying so; if it did, the quotes are YouTube\'s '
    + 'translation, not the speaker\'s words.';                            // the host's, word for word
  const TIMING = 'Timing: caption timing estimated, not checked by ear.';   // as the card says it
  const COMMAND = 'python3 host/install.py install';
  const PRODUCTS = new Map([['codex', 'Codex'], ['claude', 'Claude Code']]);   // names a viewer knows
  const STATES = {running: 'running', done: 'done', failed: 'failed', cancelled: 'stopped by you',
    stopped: 'stopped without a result'};                                 // the five states
  const LIVE_PARTS = [['missing', 'not found on the live page'], ['unread', 'page could not be read'],
    ['unknown', 'not checked live']];                                   // the host's live_counts, in this order

  // The watch page's video id: https://www.youtube.com/watch with exactly one v parameter of 11 ID characters.
  function parseVideoId(href) {
    let u;
    try { u = new URL(href); } catch (e) { return null; }
    if (u.protocol !== 'https:' || u.hostname !== 'www.youtube.com' || u.port !== '' || u.pathname !== '/watch') return null;
    const v = u.searchParams.getAll('v');
    return v.length === 1 && VIDEO_ID.test(v[0]) ? v[0] : null;
  }

  function safeHttpUrl(s) {
    if (typeof s !== 'string') return null;
    let u;
    try { u = new URL(s); } catch (e) { return null; }
    return u.protocol === 'http:' || u.protocol === 'https:' ? u.href : null;
  }

  function text(v) { return typeof v === 'string' ? v : (v === undefined || v === null ? '' : String(v)); }

  function el(doc, tag, content, style) {
    const e = doc.createElement(tag);
    if (style) e.setAttribute('style', style);
    if (content !== undefined) e.appendChild(doc.createTextNode(text(content)));
    return e;
  }

  function label(l, inferred) { return '«' + (l === null || l === undefined ? '–' : text(l)) + (inferred ? '*' : '') + '»'; }

  function link(doc, url, shown) {
    const href = safeHttpUrl(url);
    if (!href) return el(doc, 'span', text(shown) + ' [not a web link: ' + text(url) + ']');
    const a = el(doc, 'a', shown || href);
    a.setAttribute('href', href);
    a.setAttribute('target', '_blank');
    a.setAttribute('rel', 'noopener noreferrer');
    return a;
  }

  // The selection: one heading and one text line per voice turn, the start marked when it is the proposed one
  // then what Send would send. A span without pieces (v0.5.1 replies) shows its words under one heading.
  // a span with sentences shows each sentence as its own element, greyed out when it is not sent;
  // opts.onSentence(node, sentence) is called for every sentence but the clicked one, so the caller can make it a
  // toggle. The size line counts only what is sent.
  // every sentence chunk has a bar in front of it; opts.added (first word indices) are highlighted, and
  // opts.removed (sentences) are shown struck through above the selection, so the eye sees the chunk Back adds or
  // Forward removes; the caller clears both after a moment.
  function renderPreview(doc, span, opts) {
    const box = el(doc, 'div');
    const o = opts || {};
    const pieces = Array.isArray(span.passage) && span.passage.length ? span.passage : null;
    const sents = Array.isArray(span.sentences) && span.sentences.length ? span.sentences : null;
    if (sents) {
      const added = new Set(Array.isArray(o.added) ? o.added : []);
      const removed = Array.isArray(o.removed) ? o.removed : [];
      if (removed.length) {
        const gone = el(doc, 'div', undefined, 'margin:6px 0;white-space:pre-wrap');
        removed.forEach((s, k) => {
          if (k) gone.appendChild(doc.createTextNode(' '));
          gone.appendChild(el(doc, 'del', s && s.words, LEAVING));
        });
        box.appendChild(gone);
      }
      const groups = [];
      for (const s of sents) {
        if (!groups.length || groups[groups.length - 1].turn !== s.turn) groups.push({turn: s.turn, list: []});
        groups[groups.length - 1].list.push(s);
      }
      groups.forEach((g, i) => {
        for (const k of Array.isArray(g.list[0].skips_before) ? g.list[0].skips_before : []) {   // never a sentence
          const n = el(doc, 'div', k, SKIP);
          n.setAttribute('data-pmc', 'skip');
          box.appendChild(n);
        }
        box.appendChild(el(doc, 'div', label(g.list[0].speaker_label, g.list.some(s => s.inferred === true)) + ' at '
          + text(g.list[0].time) + (i === 0 && o.proposed ? ' (proposed start)' : '')
          + (i === groups.length - 1 && span.partial ? ' (up to the last finished word)' : ''), 'font-weight:600'));
        const line = el(doc, 'div', undefined, 'margin:6px 0;white-space:pre-wrap');
        g.list.forEach((s, k) => {
          if (k) line.appendChild(doc.createTextNode(' '));
          const n = el(doc, 'span', s.words, [CHUNK].concat(s.excluded === true ? ['color:#999'] : [],
            added.has(s.first) ? [ADDED] : []).join(';'));
          if (s.anchor !== true && typeof o.onSentence === 'function') o.onSentence(n, s);
          line.appendChild(n);
        });
        box.appendChild(line);
      });
      if (sents.some(s => s.excluded === true)) {
        box.appendChild(el(doc, 'div', 'Greyed-out sentences are not in the selected passage; still sent as background. '
          + GAP + ' marks where they leave a gap.', 'color:#444'));           // what greying out does
      } else if (sents.length > 1 && typeof o.onSentence === 'function') {
        box.appendChild(el(doc, 'div', 'Click a sentence to grey it out; the clicked sentence always stays.', 'color:#444'));
      }
    } else if (!pieces) {
      box.appendChild(el(doc, 'div', label(span.speaker_label, span.inferred) + ' at ' + text(span.mark_time)
        + (span.partial ? ' (up to the last finished word)' : ''), 'font-weight:600'));
      box.appendChild(el(doc, 'div', span.words, 'margin:6px 0;white-space:pre-wrap'));
    } else {
      pieces.forEach((p, i) => {
        box.appendChild(el(doc, 'div', label(p.speaker_label, p.inferred) + ' at ' + text(p.time)
          + (i === 0 && opts && opts.proposed ? ' (proposed start)' : '')
          + (i === pieces.length - 1 && span.partial ? ' (up to the last finished word)' : ''), 'font-weight:600'));
        box.appendChild(el(doc, 'div', p.words, 'margin:6px 0;white-space:pre-wrap'));
      });
    }
    const z = span.size;
    if (z && typeof z === 'object') {
      box.appendChild(el(doc, 'div', 'Selected passage: ' + text(z.passage_words) + ' words. Sent to the agent: the '
        + 'transcript up to the mark (' + text(z.transcript_words) + ' words) with the passage, about '
        + text(z.approx_tokens) + ' tokens (estimate: characters \u00f7 4; the skill\'s fixed instructions are not '
        + 'counted).', 'color:#444'));
    }
    const track = span.track && typeof span.track === 'object' ? span.track : null;
    const tline = track ? transcriptLine(track) : span.transcript_source;            // the host's words, here
    if (typeof tline === 'string' && tline) {         // the transcript's source
      box.appendChild(el(doc, 'div', tline, 'color:#444'));
    }
    const lang = span.language && typeof span.language === 'object' ? span.language : null;
    if (lang) {                                        // who names the language
      box.appendChild(el(doc, 'div', lang.source === 'player' ? 'Language: ' + text(lang.name) + ' (named by the player).'
        : UNNAMED, 'color:#444'));
    }
    if (track && track.type === 'not named') box.appendChild(el(doc, 'div', NAMING, 'color:#444'));
    if (track) box.appendChild(el(doc, 'div', TIMING, 'color:#444'));   // a caption preview only
    for (const k of limitsOf(span.limited)) box.appendChild(el(doc, 'div', LIMITS[k], 'color:#444'));
    if (sents && sents.some(s => Array.isArray(s.skips_before) && s.skips_before.length)) {
      box.appendChild(el(doc, 'div', 'A line in italics marks a stretch not heard as captions; no quote joins its two '
        + 'sides.', 'color:#444'));
    }
    if (typeof span.refusal === 'string') {
      box.appendChild(el(doc, 'div', 'Cannot send these words: ' + span.refusal
        + '. Mark again at another moment.', 'color:#a00'));
    }
    return box;
  }

  // The start proposal's state: pending, being shown, applied, not applied, failed with the selection
  // kept, or off with the reason.
  function renderProposal(doc, p, back) {
    const box = el(doc, 'div');
    if (!p) return box;
    let t;
    if (p.state === 'pending') t = text(p.harness) + ' is proposing where the point starts; Send sends what is shown now.';
    else if (p.state === 'off') {
      t = 'No start proposal from ' + text(p.harness) + ': ' + text(p.reason) + '. Back and Forward choose the start.';
    } else if (p.state === 'applying') {
      t = text(p.harness) + ' proposed a start ' + text(p.back) + ' sentence(s) before the clicked one; loading it. '
        + 'Until it is shown, Send sends what is shown now.';
    } else if (p.state === 'done' && p.applied === true && p.back === back) {
      t = 'Start proposed by ' + text(p.harness) + ': ' + text(p.reason);
    } else if (p.state === 'done') {
      t = text(p.harness) + ' proposed a start ' + text(p.back) + ' sentence(s) before the clicked one: ' + text(p.reason)
        + (p.ignored ? ' (not applied: you had already changed the selection)' : '');
    } else {
      t = 'No start proposed (' + text(p.reason) + '); '
        + (p.ignored ? 'your selection is unchanged.' : 'the clicked sentence stays selected.');
    }
    box.appendChild(el(doc, 'div', t, 'margin:4px 0;color:#444;font-style:italic'));
    return box;
  }

  // Harnesses that are configured but off, each with its reason; `none` when no harness is offered at all.
  function renderOff(doc, off, none, install) {
    const box = el(doc, 'div');
    if (none) box.appendChild(el(doc, 'div', 'No agent can be offered.', 'color:#a00;font-weight:600'));
    const at = install && typeof install === 'object' && typeof install.folder === 'string' ? install : null;
    if (none && at) {                                  // what is missing and the one command, where
      box.appendChild(el(doc, 'div', 'Codex is not set up for this user. In Terminal, in the folder ' + at.folder
        + ', run: ' + text(at.command || COMMAND), 'color:#a00'));
    }
    for (const o of Array.isArray(off) ? off : []) {
      box.appendChild(el(doc, 'div', o && o.kind === 'not switched on'           // set up, not switched on
        ? (PRODUCTS.get(o.name) || text(o.name)) + ' is not offered in this version: ' + text(o.reason) + '.'
        : (PRODUCTS.get(o && o.name) || text(o && o.name)) + ' is off: ' + text(o && o.reason), 'color:#666'));
    }
    return box;
  }

  function renderStatus(doc, r) {
    const box = el(doc, 'div');
    const t = r && r.type;
    if (t === 'running') {
      box.appendChild(el(doc, 'div', 'Running (' + text(r.harness) + '): ' + text(r.elapsed_s) + ' s'
        + (r.stopping === true ? '; stopping' : r.phase === 'checking' ? '; the agent has finished; the host is checking '
          + 'the card' : '')));
    } else if (t === 'accepted') box.appendChild(el(doc, 'div', 'Sent; job ' + text(r.job)));
    else if (t === 'failed') {
      box.appendChild(el(doc, 'div', 'Failed: ' + text(r.reason), 'color:#a00;font-weight:600'));
      for (const f of Array.isArray(r.fails) ? r.fails : []) box.appendChild(el(doc, 'div', '- ' + text(f)));
    } else if (t === 'crashed') box.appendChild(el(doc, 'div', 'Crashed: ' + text(r.reason), 'color:#a00;font-weight:600'));
    else if (t === 'cancelled') {                     // its own line, never "Failed:"
      box.appendChild(el(doc, 'div', 'Stopped: ' + text(r.reason) + '.', 'color:#a60;font-weight:600'));
      if (typeof r.made_line === 'string' && r.made_line) box.appendChild(el(doc, 'div', r.made_line, 'color:#444'));
    } else if (t === 'orphaned') box.appendChild(el(doc, 'div', 'Stopped without a result: ' + text(r.reason) + '.',
      'color:#a00;font-weight:600'));
    else if (t === 'stopping') box.appendChild(el(doc, 'div', r.already === true ? 'Already stopping.' : 'Stopping the card agent ...'));
    else if (t === 'not-stopped') box.appendChild(el(doc, 'div', 'Not stopped: ' + text(r.reason) + '.', 'color:#a60'));
    else if (r && r.older === true && r.error === 'extension: request refused') {
      box.appendChild(el(doc, 'div', olderText(r.worker), 'color:#a00;font-weight:600'));
    } else if (r && r.bridge === 'unreachable') {        // Chrome could not reach the host at all
      box.appendChild(el(doc, 'div', 'The bridge is not installed or cannot start. In Terminal, in the Armchair Tracer '
        + 'folder, run: ' + COMMAND + ' (its doctor names anything else that is missing).', 'color:#a00;font-weight:600'));
      box.appendChild(el(doc, 'div', 'Chrome said: ' + text(r.chrome), 'color:#777;font-size:11px'));
    } else if (r && r.extension === 'unreachable') {   // this tab still runs a reloaded extension's script
      box.appendChild(el(doc, 'div', 'This tab lost its connection to the extension (it was reloaded or updated): '
        + 'reload this YouTube tab.', 'color:#a00;font-weight:600'));
      box.appendChild(el(doc, 'div', 'Chrome said: ' + text(r.chrome), 'color:#777;font-size:11px'));
    } else box.appendChild(el(doc, 'div', 'Error: ' + text(r && r.error), 'color:#a00'));
    return box;
  }

  // the cards list (the host's jobs reply): one row per card, newest first, each with what the host
  // recorded (video, Mark time, start time, state); `open(row)` is called on a trusted click of a row's Open.
  function listLine(row) {
    const t = Number(row && row.requested);
    const d = Number.isFinite(t) ? new Date(t * 1000) : null;
    const when = d ? d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0')
      + ' ' + String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0') : 'not known';
    const st = STATES[row && row.state] || 'not known';
    return 'Video ' + text(row && row.video_id) + ', Mark at ' + (Number.isFinite(Number(row && row.mark_s)) && row.mark_s !== null
      ? clockText(row.mark_s) : 'not known') + ', sent ' + when + ': ' + st
      + (row && row.state === 'running' && row.phase === 'checking' ? ' (being checked)' : '')
      + (row && row.agent_running === true ? ' (its agent is still running)' : '');
  }
  function quotaText(n, harness) {                     // the third-card warning
    const plan = harness === 'claude' ? 'Claude' : 'ChatGPT';                 // the harness's own plan
    return text(n) + ' cards\' agents are running now. Each running card uses your ' + plan + ' plan\'s quota at the same '
      + 'time, and the plan may refuse or slow them. This product cannot see your quota; stopping a card does not give '
      + 'back what it has used.';
  }
  // a reopened card is shown as recorded: which version made it.
  function recordedLine(r) {
    const m = r && r.card && r.card.made_with && typeof r.card.made_with === 'object' ? r.card.made_with : null;
    return m && typeof m.product === 'string' && m.product ? 'Shown as recorded by ' + (typeof m.name === 'string' && m.name ? m.name : 'podcast-mark-card') + ' ' + m.product + '.'
      : 'Shown as recorded; the version that made it was not recorded (cards made before 0.7c).';
  }

  // what the overlay cut, in the host's order; a list from the host or v0.7a's true (the word limit).
  function limitsOf(x) {
    if (x === true) return ['words'];
    return Array.isArray(x) ? Object.keys(LIMITS).filter(k => x.includes(k)) : [];
  }
  // the player named the track, or switched it, mid-way: when, and that the captions heard before are not used.
  function restartText(r) {
    if (!r || typeof r !== 'object' || typeof r.name !== 'string') return null;
    if (!r.name) {                                     // a notice this extension could not read
      return 'The player showed a track notice this extension could not read at ' + clockText(r.t)
        + '; captions heard before that are not used.';
    }
    return (r.before ? 'The player switched the captions from ' + text(r.before) + ' to ' + r.name
      : 'The player named the track (' + r.name + ')') + ' at ' + clockText(r.t)      // not "has just"
      + '; captions heard before that are not used.';
  }
  // what the captions are, for each state of the track: the host's captions.source_line, word for word.
  function transcriptLine(track) {
    const t = track && track.type, n = track && typeof track.name === 'string' ? track.name : '';
    if (t === 'creator') return 'Transcript: Captions from the uploader ("' + n + '"); they may be the uploader\'s '
      + 'translation, not the words spoken.';
    if (t === 'auto-generated') return 'Transcript: YouTube\'s automatic captions ("' + n + '"; none from the uploader '
      + 'were used); words may be misheard.';
    if (t === 'named') return 'Transcript: Captions as shown; the player named the track "' + n + '", which this '
      + 'extension cannot classify. ' + TRANSLATION;
    return 'Transcript: Captions as shown; the player did not say whether they are the uploader\'s, YouTube\'s automatic '
      + 'captions or YouTube\'s auto-translation. ' + TRANSLATION;
  }
  // the verdict line's live label, from the host's counts for this claim; nothing when every source was found.
  function liveLabel(k) {
    const c = k && k.live_counts && typeof k.live_counts === 'object' ? k.live_counts : null;
    if (!c || !Number.isInteger(c.sources)) return '';
    const parts = LIVE_PARTS.filter(([key]) => Number.isInteger(c[key]) && c[key] > 0).map(([key, w]) => c[key] + ' ' + w);
    return parts.length ? ' \u2014 live check of ' + c.sources + (c.sources === 1 ? ' source: ' : ' sources: ')
      + parts.join('; ') : '';
  }
  // the Host check line's lists, from the host's summary (claim numbers); nothing when there is nothing.
  function liveLists(s) {
    const out = [];
    for (const [key, w] of [['live_not_found', 'not found on the live page'], ['live_not_read', 'page could not be read'],
      ['live_not_checked', 'not checked live']]) {
      const l = Array.isArray(s[key]) ? s[key].filter(Number.isInteger) : [];
      if (l.length) out.push('; ' + w + ': claim' + (l.length === 1 ? ' ' : 's ') + l.join(', '));
    }
    return out.join('');
  }

  // A source's live status as the card states it.
  function sourceStatus(src) {
    const own = src.live === 'unconfirmed' && typeof src.live_reason === 'string'
      && (src.live_reason === BUDGET || src.live_reason.startsWith(NO_TEXT));
    return own ? 'unconfirmed (' + src.live_reason + ')' : (LIVE[src.live] || LIVE.unknown)
      + (typeof src.live_reason === 'string' && src.live_reason ? ': ' + src.live_reason : '');
  }

  // the size of the passage sent, from the host's record (passage_size), never recounted from a list
  // that may have been shortened; older replies without it are counted from their passage (gap markers excluded).
  function passageLine(c) {
    const z = c.passage_size;
    let n, from;
    if (z && typeof z === 'object' && Number.isInteger(z.words)) { n = z.words; from = z.start; }
    else if (Array.isArray(c.passage) && c.passage.length) {
      n = c.passage.reduce((k, p) => k + text(p && p.words).split(/\s+/).filter(w => w && w !== GAP).length, 0);
      from = c.passage[0] && c.passage[0].time;
    } else return null;
    return 'Passage sent: ' + n + ' words, from ' + text(from) + '; the marked words start at ' + text(c.mark_time) + '.';
  }

  // The card as a list of lines, shared by the panel (renderCard) and the Copy text (cardText), so both say the same.
  // A line is {t: text, s: style} or, for a source, {src}.
  function cardLines(r) {
    const c = (r && r.card) || {}, s = (r && r.summary) || {};
    const out = [];
    if (c.truncated === true) {                                 // shortened to fit one reply
      out.push({t: 'This card was shortened to fit the panel; the whole card is in final.json in the run folder named '
        + 'below.', s: 'color:#a00'});
    }
    const pl = passageLine(c);                                  // the passage sent with the job
    if (pl) out.push({t: pl, s: 'color:#444'});
    if (typeof c.transcript_source === 'string' && c.transcript_source) {   // the transcript's source line
      out.push({t: c.transcript_source, s: 'color:#444'});
    }
    const cap = c.captions && typeof c.captions === 'object' ? c.captions : null;
    if (cap) {                                                  // from the host's record of the job
      if (typeof cap.language === 'string' && cap.language) out.push({t: cap.language + '.', s: 'color:#444'});
      if (typeof cap.subtitles === 'string' && cap.subtitles) out.push({t: cap.subtitles, s: 'color:#444'});
      out.push({t: text(cap.speaker), s: 'color:#444'});
      out.push({t: 'Timing: ' + text(cap.timing) + '.', s: 'color:#444'});
      for (const t of Array.isArray(cap.limited) ? cap.limited : []) out.push({t: text(t), s: 'color:#444'});
      out.push({t: text(cap.cleanup), s: 'color:#444'});
    }
    const m = c.move || {};
    out.push({t: 'Move: ' + text(m.label) + '. ' + text(m.why)});
    const p = c.prompted_by || {};
    out.push({t: 'Prompted by (' + text(p.status) + '): ' + text(p.explanation), s: 'margin-top:6px'});
    for (const q of Array.isArray(p.spans) ? p.spans : []) {
      out.push({t: label(q.speaker_label) + ' ' + text(q.time) + ': "' + text(q.quote) + '"', s: 'margin-left:10px', i: 1});
    }
    (Array.isArray(c.claims) ? c.claims : []).forEach((k, i) => {
      out.push({t: 'Claim ' + (i + 1) + ': ' + text(k.claim), claim: true});
      out.push({t: 'Verdict: ' + text(k.verdict) + (typeof k.agent_verdict === 'string'     // not checked, and why
        ? ' (' + text(k.not_checked_reason) + '; the agent\'s verdict was "' + k.agent_verdict + '")' : '')
        + liveLabel(k), s: 'font-weight:600'});                         // in the verdict line itself
      out.push({t: 'What the evidence shows and does not show: ' + text(k.evidence_statement)});
      out.push({t: 'Reasoning: ' + text(k.reasoning), s: 'color:#444'});
      for (const src of Array.isArray(k.sources) ? k.sources : []) out.push({src});
    });
    out.push({t: 'Limits: ' + text(c.limits), s: 'margin-top:8px', top: true});
    out.push({t: 'Host check: quotes ' + text(s.quotes_ok) + '/' + text(s.quotes_total)
      + ' in the transcript; passages ' + text(s.passages_saved_ok) + '/' + text(s.passages_total)
      + ' in saved pages; live pages ' + text(s.passages_live_ok) + ' found, ' + text(s.passages_live_missing)
      + ' missing, ' + text(s.passages_unconfirmed) + ' unconfirmed' + liveLists(s)          // no "problems"
      + (Number.isInteger(s.claims_unchecked) && s.claims_unchecked > 0 ? '; claims not checked ' + s.claims_unchecked : ''),
      s: 'margin-top:8px;color:#444'});
    const made = c.made_with && typeof c.made_with === 'object' ? c.made_with : null;      // the host's line
    out.push({t: made && typeof made.line === 'string' && made.line ? made.line
      : 'Made with: not recorded (cards made before version 0.7c do not record it).', s: 'color:#444'});
    if (made && typeof made.warning === 'string' && made.warning) out.push({t: made.warning, s: 'color:#a60'});
    return out;
  }

  const OMITTED = '(link too long to show here; see final.json)';     // a link is kept whole or dropped

  // The card goes under the preview of the span that was sent, which already shows voice, time and words once.
  function renderCard(doc, r) {
    const box = el(doc, 'div');
    let cb = null;
    for (const line of cardLines(r)) {
      if (line.claim) {
        cb = el(doc, 'div', undefined, 'margin-top:8px;padding-top:6px;border-top:1px solid #ccc');
        box.appendChild(cb);
      } else if (line.top) cb = null;
      const to = cb || box;
      if (line.src) {
        const src = line.src, sb = el(doc, 'div', undefined, 'margin-left:10px');
        if (src.url_omitted === true) sb.appendChild(el(doc, 'span', text(src.publisher) + ' ' + OMITTED));
        else sb.appendChild(link(doc, src.url, text(src.publisher) || text(src.url)));
        sb.appendChild(el(doc, 'span', ' (' + text(src.date) + '); ' + sourceStatus(src)));
        sb.appendChild(el(doc, 'div', '"' + text(src.passage) + '"', 'color:#444'));
        to.appendChild(sb);
      } else to.appendChild(el(doc, 'div', line.t, line.s));
    }
    return box;
  }

  // a card shortened to fit one reply is copied as a shortened view, and says so before it is copied.
  function shortened(r) { return !!(r && r.card && r.card.truncated === true); }
  function copyLabel(r) { return shortened(r) ? 'Copy shortened view' : 'Copy'; }
  function copiedText(r) {
    return shortened(r) ? 'Copied the shortened view; its first lines say what was left out.' : 'Copied.';
  }
  // What the host's shortening left out (card.shortened: text_chars, list_items), as the copied text states it.
  // when the copied passage holds a GAP, the view cannot say where it came from (a cut, a recorded gap
  // or the transcript: offsets are not used in a shortened view), and `marks` makes the text say so.
  const ORIGIN = ' This shortened view cannot say where each ' + GAP + ' in the passage comes from: a cut, a place '
    + 'where greyed-out sentences were left out, or the transcript itself.';
  function leftOut(c, marks) {
    const z = c && typeof c.shortened === 'object' && c.shortened ? c.shortened : {};
    const n = z.text_chars, k = z.list_items;
    if (!Number.isInteger(n) || !Number.isInteger(k) || n <= 0) {
      return 'Shortened view: the card was too large to send to the panel, so its texts were left out. The whole card '
        + 'is in final.json in the run folder named at the end.';
    }
    return 'Shortened view: the card was too large to send to the panel whole. Each text longer than ' + n
      + ' characters was cut there and ends in " ' + GAP + '"; each list keeps its first ' + k + ' items; a link longer '
      + 'than ' + n + ' characters was left out.' + (marks ? ORIGIN : '') + ' The whole card is in final.json in the run '
      + 'folder named at the end.';
  }

  // the passage's recorded gaps (passage_gaps: [piece, offset in characters] of each GAP the host put
  // there), as a set of 'piece:offset'; null when the record has none (a reply made before v0.6a.4).
  function gapSet(gaps) {
    return Array.isArray(gaps) ? new Set(gaps.filter(g => Array.isArray(g) && g.length === 2).map(g => g[0] + ':' + g[1]))
      : null;
  }
  // A piece's words for Copy: a GAP at a recorded gap stays as it is; any other GAP was said in the transcript and is
  // followed by SAID, so it is never read as a gap. Offsets count characters (code points), as the host does.
  const SAID = ' (in the transcript)';
  function pieceWords(words, i, gaps, seen) {
    const cs = Array.from(text(words));
    if (!gaps) return cs.join('');
    let out = '';
    for (let k = 0; k < cs.length; k++) {
      if (cs.slice(k, k + 3).join('') === GAP) {
        const gap = gaps.has(i + ':' + k);
        if (gap) seen.push(i + ':' + k);
        out += GAP + (gap ? '' : SAID);
        k += 2;
      } else out += cs[k];
    }
    return out;
  }
  // the whole card as plain text, as the panel shows it: the passage sent (each voice turn on its own
  // line, gap markers kept), the card's lines with each source's URL and check status, and the run folder.
  // from the host's final record (the status reply): its passage when it has one, else the preview's.
  // with the record's gaps (passage_gaps), a line after the passage says how many places GAP marks where
  // greyed-out sentences were left out, and a GAP said in the transcript is marked as such (pieceWords); a shortened
  // view's texts may be cut, so there the passage is copied as it is.
  function cardText(sent, r) {
    const out = ['Armchair Tracer'];
    const own = r && r.card && Array.isArray(r.card.passage) && r.card.passage.length ? r.card.passage : null;
    const pieces = own || (sent && Array.isArray(sent.passage) ? sent.passage : []);
    if (shortened(r)) out.push(leftOut(r.card, pieces.some(p => text(p && p.words).includes(GAP))));
    const gaps = shortened(r) ? null : gapSet(own ? r.card.passage_gaps : sent && sent.passage_gaps), seen = [];
    const skips = r && r.card && r.card.captions && Array.isArray(r.card.captions.skips) ? r.card.captions.skips : [];
    pieces.forEach((p, i) => {
      for (const k of skips) if (k && k.before_piece === i) out.push(text(k.text));   // on its own line
      out.push(label(p.speaker_label, p.inferred) + ' at ' + text(p.time) + ': ' + pieceWords(p.words, i, gaps, seen));
    });
    if (seen.length) {
      out.push(GAP + ' marks ' + seen.length + (seen.length === 1 ? ' place' : ' places') + ' where greyed-out '
        + 'sentences were left out of the passage checked.');
    }
    for (const line of cardLines(r)) {
      if (line.claim) out.push('');
      if (line.src) {
        const src = line.src;
        out.push('  Source: ' + (text(src.publisher) || text(src.url)) + ' (' + text(src.date) + '); ' + sourceStatus(src));
        out.push('    ' + (src.url_omitted === true ? OMITTED : text(src.url)));
        out.push('    "' + text(src.passage) + '"');
      } else out.push((line.i ? '  ' : '') + line.t);
    }
    if (r && typeof r.folder === 'string' && r.folder) out.push('Run folder: ' + r.folder);
    return out.join('\n') + '\n';
  }

  // The job's run folder, as plain selectable text (no link): the user can open it in Finder.
  function renderFolder(doc, folder) {
    const box = el(doc, 'div');
    if (typeof folder === 'string' && folder) {
      box.appendChild(el(doc, 'div', 'Run folder: ' + folder, 'margin-top:8px;color:#444;user-select:text;'
        + 'font-family:ui-monospace,monospace;word-break:break-all'));
    }
    return box;
  }

  // the host's clock rule (build_job.clock): MM:SS below one hour, H:MM:SS from one hour on.
  function clockText(s) {
    const t = Math.floor(Number(s) || 0), h = Math.floor(t / 3600), m = Math.floor(t / 60) % 60, x = t % 60;
    return (h ? h + ':' : '') + String(m).padStart(2, '0') + ':' + String(x).padStart(2, '0');
  }
  // Chrome still runs another copy of this extension's service worker than this panel's; only the
  // steps seen to work in a live run (quitting Chrome; loading the folder again if Chrome then lost it; reloading the tab).
  function olderText(worker) {
    return 'Chrome is still running ' + (typeof worker === 'string' && worker ? 'version ' + worker
      : 'an older version') + ' of this extension\'s background part; this panel is ' + VERSION + '. To fix it: quit '
      + 'Google Chrome completely (Chrome menu, Quit Google Chrome) and open it again; then on chrome://extensions, if '
      + 'Armchair Tracer is missing, press Load unpacked and choose its extension folder again; then reload this '
      + 'YouTube tab.';
  }
  // how the panel names a choice: "gpt-6.1-sol, effort high".
  function choiceText(c) {
    return c && typeof c.model === 'string' && c.model ? text(c.model) + (typeof c.effort === 'string' && c.effort
      ? ', effort ' + c.effort : '') : '';
  }
  // what a caption Mark keeps and what Send gives away, as rules over the state, never fixed numbers.
  function captionLines(span, harness, choice) {
    const out = ['Captions are read from this tab as the player shows them, only while it is open: nothing is fetched, '
      + 'and they are kept in memory for this video until you leave it, reload or close the tab.'];
    const named = choiceText(choice);                                         // the model and effort
    out.push('Send gives ' + text(harness) + (named ? ' (' + named + ')' : '') + ' the selected words and the captions heard before them'
      + (limitsOf(span && span.limited).includes('words') ? ' (the last 6,000 words at most)' : '') + ', for the card; the job folder with '
      + 'that text stays on this machine. Nothing is sent before Send.');
    return out;
  }
  // the speaker line under a caption preview: nobody, or the name the viewer set for exactly this selection.
  function speakerText(sp) {
    return sp && typeof sp.name === 'string' && sp.name
      ? 'Speaker: ' + sp.name + ' (speaker set by the viewer, for this selection only).'
      : 'Speaker: not identified (captions carry no speakers); the card says "said in this passage".';
  }

  const PMC = {parseVideoId, safeHttpUrl, renderPreview, renderProposal, renderOff, renderStatus, renderCard, renderFolder,
    cardText, copyLabel, copiedText, clockText, captionLines, speakerText, restartText, transcriptLine, listLine,
    quotaText, recordedLine, olderText, choiceText, VERSION};
  if (typeof module === 'object' && module && module.exports) module.exports = PMC;
  else root.PMC = PMC;
})(globalThis);
