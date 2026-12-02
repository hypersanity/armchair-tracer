// Armchair Tracer overlay: a Mark button next to the video's title actions and a panel at the top of the
// right-hand column, on YouTube watch pages only; neither covers the player or YouTube's own controls.
// Loaded on every www.youtube.com page so in-page navigation into a video works; it follows navigation by
// checking the URL once a second. No network requests and no keyboard shortcuts: every request goes to the
// extension's service worker (background.js), which relays it to the native host. Every action (Mark, Back, Forward,
// grey-out, the harness, model and effort choice, Send, Stop, Copy) acts only on real user input (event.isTrusted);
// the span and the harness live in this script's state, never in the page.
//
// Mark: the time comes from the watch page's own player. The card is built from the captions the player shows:
// captions.js records them in this tab, in memory, from page load, for the current video only (Close and a new Mark
// keep that history; leaving the video, a reload or closing the tab drops it). Mark freezes the words heard by then
// into one snapshot, at the player's time rounded down to the millisecond, before anything is awaited; every preview,
// Back, Forward, grey-out and Send of that Mark uses that snapshot and the digest the host returned for it, never
// newer captions. Mark uses captions only while CC is pressed on and the caption box is bound; with CC off or no
// captions heard the panel says so and sends nothing. A track YouTube translated (">>" in its name) is refused at Mark
// (the host refuses it too). The preview's Transcript line says what the captions are (lib.js transcriptLine): the
// track the player named, or that track names are read only from YouTube's English interface and the card agent
// names the language; after a new caption history it says when, and that the captions heard before are not used.
//
// The preview: the clicked sentence shows at once; Back and Forward move only the start (a bar marks every sentence
// chunk, and the chunk they add or remove shows for a moment); a click on a sentence greys it out or restores it
// (never the clicked sentence); the host works out the passage, which Send sends as shown. A proposal of where the
// point starts is applied only once its whole preview has arrived and the selection is still current, unedited and
// unsent; a proposal that is off says why. The viewer may set a speaker for exactly the selection shown (any change
// of the selection or a new Mark clears it). Mark preselects the harness, model and effort the host remembers; the
// viewer may change them for this card (model and effort as two lists, from the host's own offer); harnesses that
// are off are listed with their reason. The panel says what Send gives the agent's provider and what is stored.
//
// Send carries the pair chosen, this extension's version and YouTube's interface language at the Mark; the host
// checks everything again. Send may first be answered with the third-card warning: "Send anyway" sends again, and its
// "Don't show this again" box turns the warning off on the host; the card list offers to turn it back on. A running
// card has Stop (disabled after the first click; offered only while its card agent runs) and says that Close keeps
// it running; Close, a reload and leaving the video never stop a card. A finished card has a Copy button that copies
// it as plain text and says whether it could; a card shortened to fit one reply offers "Copy shortened view".
// "Cards" beside Mark lists the last 20 cards of this machine from the host (any video) and opens any of them, as
// recorded; a reopened card's head is its list row. The panel title shows the extension's version.
//
// A request never hangs: when this tab's script has lost the extension (sendMessage throws at once, or
// chrome.runtime is gone), every action ends in the line that says to reload the tab. A reply whose `worker` is not
// this panel's version comes from another copy of the service worker: the panel says so at the top, in plain words,
// and goes on. Codex not set up names the folder and the command.
(function () {
  'use strict';
  if (window.top !== window || !globalThis.PMC) return;
  const PMC = globalThis.PMC;
  const POLL_MS = 3000, PROPOSAL_POLL_MS = 1500, FLASH_MS = 1500, NAME_MAX = 64;
  const CAP = globalThis.PMC_CAPTIONS || null;
  const VERSION = (() => {                           // as Chrome's extensions page shows it (version_name)
    try {
      const m = chrome.runtime.getManifest();
      return typeof m.version_name === 'string' ? m.version_name : typeof m.version === 'string' ? m.version : '';
    } catch (e) { return ''; }
  })();
  const BUTTON_AT = ['ytd-watch-metadata #actions', '#above-the-fold #top-row', '#secondary-inner', '#secondary'];
  const PANEL_AT = ['#secondary-inner', '#secondary', 'ytd-watch-metadata'];
  const S = {video: null, epoch: 0, time: null, back: 0, span: null, seq: 0, pending: false, sent: null, job: null,
    harness: null, harnesses: [], off: [], timer: null, proposal: null, edited: false, ptimer: null, exclude: [],
    done: null, copied: null, flash: null, ftimer: null, duration: null,
    source: null, snap: null, speaker: null, naming: false, warn: null, note: null, reopened: null, stopped: false,
    ui: null, uiNotice: null, quota: null, said: null, older: null, choices: null, pick: {}};
  let button = null, cards = null, panel = null, body = null, cap = null;   // cap: this tab's caption recorder for the current video

  function lost(e) {                                   // only where the relay itself failed
    const said = String(e && e.message || e);
    return {type: 'error', error: 'extension: ' + said, extension: 'unreachable', chrome: said};
  }
  function ask(message) {                              // never throws, never hangs on a throw
    let p;
    try { p = chrome.runtime.sendMessage(message); } catch (e) { return Promise.resolve(lost(e)); }
    return Promise.resolve(p).then(r => {
      if (!r || typeof r !== 'object') return {type: 'error', error: 'extension: no reply'};
      if (r.worker === PMC.VERSION) return r;
      S.older = typeof r.worker === 'string' ? r.worker : '';             // another worker answered
      return Object.assign({}, r, {older: true});
    }, lost);
  }
  function watched() { return PMC.parseVideoId(location.href); }
  function stale(e) { return e !== S.epoch || watched() !== S.video; }

  function node(tag, content, style) {
    const n = document.createElement(tag);
    if (style) n.setAttribute('style', style);
    if (content !== undefined) n.appendChild(document.createTextNode(String(content)));
    return n;
  }
  function action(name, enabled, fn) {
    const b = node('button', name, 'margin:6px 6px 0 0');
    b.disabled = !enabled;
    b.addEventListener('click', ev => { ev.stopPropagation(); if (ev.isTrusted !== true) return; b.blur(); fn(); });
    return b;
  }
  // First child of the first anchor present; nothing until YouTube has built one (checked again every second).
  function place(el, selectors) {
    for (const s of selectors) {
      const at = document.querySelector(s);
      if (at) { if (el.parentNode !== at) at.prepend(el); return; }
    }
  }

  function reset() {
    S.epoch += 1; S.video = null; S.time = null; S.back = 0; S.span = null; S.pending = false; S.sent = null; S.job = null;
    S.proposal = null; S.edited = false; S.exclude = []; S.done = null; S.copied = null; S.flash = null;
    S.duration = null; S.source = null; S.snap = null; S.speaker = null; S.naming = false; S.warn = null; S.note = null;
    S.reopened = null; S.stopped = false; S.ui = null; S.uiNotice = null; S.quota = null; S.said = null;
    S.older = null; S.choices = null; S.pick = {};
    clearTimeout(S.timer); clearTimeout(S.ptimer); clearTimeout(S.ftimer);
    if (panel) panel.remove();
    panel = null; body = null;
  }

  function show(...nodes) {
    if (!panel) {
      panel = node('div', undefined, 'margin:0 0 12px;max-height:70vh;overflow:auto;background:#fff;color:#111;'
        + 'border:1px solid #888;border-radius:6px;padding:10px;font:13px/1.45 system-ui,sans-serif');
      const head = node('div', 'Armchair Tracer', 'font-weight:700;margin-bottom:6px');
      if (VERSION) head.appendChild(node('span', ' ' + VERSION, 'font-weight:400;color:#666'));
      head.appendChild(action('Close', true, reset));
      panel.appendChild(head);
      body = node('div');
      panel.appendChild(body);
    }
    place(panel, PANEL_AT);
    const older = S.older === null ? null : PMC.olderText(S.older);          // at the top, once
    body.replaceChildren(...(older && !nodes.some(n => n && String(n.textContent).includes(older))
      ? [node('div', older, 'color:#a00;font-weight:600;margin-bottom:6px')] : []), ...nodes);
  }

  // the programme's clock is the video inside the watch page's own player (#movie_player), read at Mark,
  // whatever other videos the page holds (a search or home preview keeps its own player outside it). An advert in
  // that player refuses the mark; an advert elsewhere does not.
  function watchClock() {
    const players = document.querySelectorAll('#movie_player');
    if (players.length !== 1) return {error: 'No watch player on this page.'};
    const player = players[0];
    const videos = player.querySelectorAll('video.html5-main-video');
    if (videos.length !== 1) return {error: 'No single video in the watch player.'};
    if (player.classList.contains('ad-showing') || player.querySelector('.ad-showing')) {
      return {error: 'An advert is playing. Mark the programme after it.'};
    }
    const t = videos[0].currentTime, d = videos[0].duration;
    if (typeof t !== 'number' || !Number.isFinite(t) || t < 0) return {error: 'The watch player has no usable time.'};
    return {time: t, duration: typeof d === 'number' && Number.isFinite(d) && d > 0 ? d : null};   // the length
  }

  async function onMark() {
    const video = watched();
    if (!video) return;
    reset();
    S.video = video;
    const e = S.epoch;
    const clock = watchClock();
    if (clock.error) return show(node('div', clock.error));
    S.time = clock.time;                               // frozen until the next Mark: no unheard words
    S.duration = clock.duration;
    S.ui = document.documentElement && typeof document.documentElement.lang === 'string'
      ? document.documentElement.lang : null;          // YouTube's interface language at Mark, as the page states it
    const frozen = freeze(video, CAP ? CAP.markMs(S.time) / 1000 : S.time);   // before anything is awaited
    const config = await ask({type: 'config', video_id: video});
    if (stale(e)) return;
    if (config.type !== 'config' || !Array.isArray(config.harnesses)) return show(PMC.renderStatus(document, config));
    S.off = Array.isArray(config.off) ? config.off.slice() : [];
    if (!config.harnesses.length) return show(PMC.renderOff(document, S.off, true, config.install));
    S.harnesses = config.harnesses.slice();
    S.harness = S.harnesses.includes(config.default) ? config.default : S.harnesses[0];
    S.choices = config.choices && typeof config.choices === 'object' ? config.choices : null;
    for (const h of S.harnesses) {
      const c = S.choices && S.choices[h];
      if (c && c.chosen && typeof c.chosen.model === 'string') S.pick[h] = {model: c.chosen.model, effort: c.chosen.effort};
    }
    const proposer = Array.isArray(config.propose) && config.propose.includes(S.harness) ? S.harness : null;
    const off = (Array.isArray(config.propose_off) ? config.propose_off : []).find(o => o && o.name === S.harness);
    if (!proposer && off) S.proposal = {state: 'off', harness: S.harness, reason: off.reason};   // say why
    if (config.source === 'captions') return captionMark(e, frozen);   // no prepared transcript
    await preview(e);                                  // the clicked sentence, at once
    if (proposer && S.span && S.back === 0 && typeof S.span.refusal !== 'string' && !S.sent && !stale(e)) propose(e, proposer);
  }

  // one proposal per Mark, with the harness chosen at Mark. It never overrides a selection the viewer has
  // already changed, nothing after Send, and nothing for an older Mark (the epoch).
  async function propose(e, harness) {
    S.proposal = {state: 'pending', harness};
    controls(e);
    const r = await ask({type: 'propose', video_id: S.video, time: S.time, harness});
    if (stale(e) || S.sent) return;
    if (r.type !== 'proposing') return proposed(e, {state: 'failed', harness, reason: r.error || r.reason || 'no answer'});
    pollProposal(e, r.token, harness);
  }

  async function pollProposal(e, token, harness) {
    const r = await ask({type: 'proposal', token});
    if (stale(e) || S.sent) return;
    if (r.type === 'proposal-running') { S.ptimer = setTimeout(() => pollProposal(e, token, harness), PROPOSAL_POLL_MS); return; }
    if (r.type === 'proposal' && Number.isInteger(r.back) && r.back >= 0) {
      return proposed(e, {state: 'done', harness, back: r.back, reason: r.reason});
    }
    proposed(e, {state: 'failed', harness, reason: r.reason || r.error || 'no answer'});
  }

  // a done proposal is applied only if the viewer has not changed the selection; its preview is fetched while the
  // old one stays shown and sendable, and replaces it only if nothing changed meanwhile (applyProposal).
  function proposed(e, p) {
    if (p.state === 'done' && (S.edited || S.pending)) p = Object.assign({}, p, {ignored: true});
    else if (p.state !== 'done') p = Object.assign({}, p, {ignored: S.edited});
    else if (p.back === S.back) p = Object.assign({}, p, {applied: true});   // nothing to fetch: it is what is shown
    else { S.proposal = Object.assign({}, p, {state: 'applying'}); controls(e); return applyProposal(e, p); }
    S.proposal = p;
    if (S.span && !S.pending) controls(e);
  }

  async function applyProposal(e, p) {
    const seq = ++S.seq, exclude = S.exclude.slice();
    const r = await ask(Object.assign({type: 'resolve', video_id: S.video, time: S.time, back: p.back, seq},
      exclude.length ? {exclude} : {}));
    if (stale(e) || S.sent) return;
    if (S.edited || S.pending || seq !== S.seq) {               // the viewer moved the start meanwhile: theirs wins
      S.proposal = Object.assign({}, p, {ignored: true});
      if (!S.pending) controls(e);
      return;
    }
    if (r.type === 'span' && r.seq === seq && r.back === p.back && r.last === S.span.last && typeof r.refusal !== 'string'
        && same(r.exclude, exclude)) {                       // a proposal never undoes the viewer's exclusions
      S.span = r; S.back = p.back;
      S.proposal = Object.assign({}, p, {applied: true});
      return controls(e);
    }
    S.proposal = {state: 'failed', harness: p.harness, reason: 'the proposed start could not be shown: '
      + (r.type === 'span' ? (r.refusal || 'a different selection came back') : (r.error || 'no answer'))};
    controls(e);
  }

  // One preview request at a time (every control is disabled meanwhile); a span reply must carry this request's
  // sequence number, and nothing that arrives after Send changes what is shown. After Back or Forward
  // (`before`: the sentences shown until then) the chunk added or removed shows for FLASH_MS.
  async function preview(e, before) {
    const seq = ++S.seq;
    S.pending = true;
    if (S.span) controls(e);
    const r = await ask(Object.assign({type: 'resolve', video_id: S.video, time: S.time, back: S.back, seq},
      S.exclude.length ? {exclude: S.exclude.slice()} : {}, S.snap ? {captions: S.snap} : {}));
    if (stale(e) || S.sent) return;
    if (r.type === 'span' && r.seq !== seq) return;
    S.pending = false;
    if (r.type !== 'span') { S.span = null; return show(PMC.renderStatus(document, r)); }
    S.span = r;
    S.exclude = Array.isArray(r.exclude) ? r.exclude.slice() : [];   // the host's: those still in the selection
    flash(e, before, r.sentences);
    controls(e);
  }

  // the sentences Back added (highlighted) or Forward removed (struck through), shown until FLASH_MS has passed.
  function flash(e, before, after) {
    clearTimeout(S.ftimer);
    S.flash = null;
    if (!Array.isArray(before) || !Array.isArray(after)) return;
    const was = new Set(before.map(s => s && s.first)), now = new Set(after.map(s => s && s.first));
    const f = {added: after.filter(s => s && !was.has(s.first)).map(s => s.first),
      removed: before.filter(s => s && !now.has(s.first))};
    if (!f.added.length && !f.removed.length) return;
    S.flash = f;
    S.ftimer = setTimeout(() => {
      if (S.flash !== f || stale(e) || S.sent) return;
      S.flash = null;
      if (S.span && !S.pending) controls(e);
    }, FLASH_MS);
  }

  function same(a, b) {
    const x = Array.isArray(a) ? a : [];
    return x.length === b.length && x.every((v, i) => v === b[i]);
  }

  // grey out a sentence of the selection, or restore it; the host then returns the passage that Send would send.
  function toggle(e, first) {
    if (S.pending || S.sent || stale(e) || !Number.isInteger(first)) return;
    S.exclude = S.exclude.includes(first) ? S.exclude.filter(x => x !== first) : S.exclude.concat([first]).sort((a, b) => a - b);
    S.speaker = null; S.naming = false;                // a speaker names one exact selection
    preview(e);
  }

  function controls(e) {
    const r = S.span, busy = S.pending, p = S.proposal;
    const row = node('div');
    row.appendChild(action('Back', !busy && r.can_back === true, () => step(e, 1)));
    row.appendChild(action('Forward', !busy && S.back > 0, () => step(e, -1)));
    for (const h of S.harnesses) row.appendChild(action(h === S.harness ? '\u2713 ' + h : h, !busy, () => choose(e, h)));
    for (const n of pickers(e, busy)) row.appendChild(n);
    row.appendChild(action('Send', !busy && typeof r.refusal !== 'string', () => send(e)));
    const proposedStart = !!p && p.applied === true && p.back === S.back;
    const onSentence = busy ? null : (n, s) => n.addEventListener('click', ev => {
      ev.stopPropagation(); if (ev.isTrusted !== true) return; toggle(e, s.first);
    });
    const f = S.flash || {added: [], removed: []};
    show(PMC.renderPreview(document, r, {proposed: proposedStart, onSentence, added: f.added, removed: f.removed}),
      ...(S.note ? [node('div', S.note, 'margin:4px 0;color:#444')] : []),        // a new caption history
      PMC.renderProposal(document, p, S.back), ...speakerRows(e, busy),
      row, ...choiceLines(), PMC.renderOff(document, S.off, false), ...explainer());
  }

  // the chosen harness's models and that model's efforts, as the host offered them; a change acts only
  // on trusted input and only on this card (the host remembers it when Send is accepted).
  function offerOf(h) {
    const c = S.choices && S.choices[h];
    return c && Array.isArray(c.models) ? c : null;
  }
  function pickFor(h) {
    const c = offerOf(h), p = S.pick[h];
    return c && c.models.length && p && typeof p.model === 'string' ? p : null;
  }
  function list(name, options, value, enabled, fn) {
    const sel = document.createElement('select');
    sel.setAttribute('style', 'margin:6px 6px 0 0');
    sel.setAttribute('aria-label', name);
    for (const [v, shown] of options) {
      const o = node('option', shown);
      o.setAttribute('value', v);
      o.value = v;
      sel.appendChild(o);
    }
    sel.value = value;
    sel.disabled = !enabled;
    sel.addEventListener('change', ev => { ev.stopPropagation(); if (ev.isTrusted !== true) return; fn(String(sel.value)); });
    return sel;
  }
  function pickers(e, busy) {
    const h = S.harness, c = offerOf(h), p = pickFor(h);
    if (!c || !p) return [];
    const m = c.models.find(x => x && x.id === p.model) || c.models[0];
    return [node('span', 'Model', 'margin-left:6px'),
      list('Model', c.models.map(x => [x.id, x.name && x.name !== x.id ? x.name + ' (' + x.id + ')' : x.id]), p.model, !busy,
        v => choosePair(e, h, v, null)),
      node('span', 'Effort'),
      list('Effort', (m.efforts || []).map(x => [x, x]), p.effort, !busy, v => choosePair(e, h, p.model, v))];
  }
  function choosePair(e, h, model, effort) {
    if (S.pending || S.sent || stale(e)) return;
    const c = offerOf(h), m = c && c.models.find(x => x && x.id === model);
    if (!m) return;
    const keep = effort || (S.pick[h] && S.pick[h].effort);
    S.pick[h] = {model, effort: (m.efforts || []).includes(keep) ? keep : m.default_effort};
    controls(e);
  }
  function choiceLines() {
    const c = offerOf(S.harness);
    if (!c) return [];
    return [...(typeof c.note === 'string' && c.note ? [node('div', c.note, 'margin:4px 0;color:#a60')] : []),
      ...(typeof c.error === 'string' && c.error ? [node('div', c.error, 'margin:4px 0;color:#a00')] : [])];
  }

  function step(e, delta) {
    if (S.pending || S.sent || stale(e) || S.back + delta < 0) return;
    const before = S.span && Array.isArray(S.span.sentences) ? S.span.sentences : null;
    S.back += delta;
    S.edited = true;                                   // a later proposal never overrides this
    S.speaker = null; S.naming = false;                // a speaker names one exact selection
    preview(e, before);
  }

  function choose(e, h) {                              // each harness keeps its own pick
    if (S.pending || S.sent || stale(e)) return;
    S.harness = h;
    controls(e);
  }

  async function send(e, confirm) {
    if (S.sent || S.pending || !S.span || typeof S.span.refusal === 'string' || stale(e)) return;
    const sp = S.span, harness = S.harness, pick = pickFor(harness);
    S.sent = sp;                                         // the card is shown under exactly this span
    clearTimeout(S.ptimer);
    show(PMC.renderPreview(document, sp), node('div', 'Sending to ' + harness
      + (pick ? ' (' + PMC.choiceText(pick) + ')' : '') + ' ...'));
    const who = speakerFor(sp);
    const r = await ask({type: 'send', video_id: S.video, first: sp.first, last: sp.last,
      mark_start_s: sp.mark_start_s, cutoff_s: sp.cutoff_s, harness,
      ...(Array.isArray(sp.exclude) && sp.exclude.length ? {exclude: sp.exclude.slice()} : {}),   // as shown
      ...(S.snap ? {captions: S.snap, snapshot_digest: sp.snapshot_digest} : {}),             // this Mark's
      ...(who ? {speaker: who} : {}),                                                           // this selection
      overlay: {version: plain(VERSION), ui_at_mark: plain(S.ui), ui_at_notice: plain(S.uiNotice)},
      ...(pick ? {model: pick.model, effort: pick.effort} : {}),
      ...(confirm ? {anyway: true, never_again: confirm.never === true} : {})});                // Send anyway
    if (stale(e)) return;
    if (r.type === 'quota-warning') { S.sent = null; S.quota = r; return quota(e); }       // nothing was written
    if (r.type !== 'accepted') return show(PMC.renderPreview(document, sp), PMC.renderStatus(document, r));
    S.job = r.job;
    S.warn = typeof r.warning === 'string' ? r.warning : null;       // a Codex version other than the one expected
    poll(e);
  }
  function plain(v) { return typeof v === 'string' && /^[A-Za-z0-9._-]{1,32}$/.test(v) ? v : null; }   // as the host checks

  // the warning before a card that would run beside two or more running agents; nothing is queued or
  // refused: "Send anyway" (a trusted click) sends again, with the box's choice.
  function quota(e) {
    const box = document.createElement('input');
    box.setAttribute('type', 'checkbox');
    const tick = node('label', undefined, 'margin:6px 0;display:block');
    tick.appendChild(box); tick.appendChild(document.createTextNode(' Don\'t show this again'));
    const row = node('div');
    row.appendChild(action('Send anyway', true, () => { if (!stale(e)) send(e, {never: box.checked === true}); }));
    row.appendChild(action('Don\'t send', true, () => { S.quota = null; controls(e); }));
    show(PMC.renderPreview(document, S.span), node('div', PMC.quotaText(S.quota.running, S.harness), 'color:#a60;margin:6px 0'),
      tick, node('div', 'With the box ticked the warning stays off for every Chrome profile of this Mac user; the Cards '
        + 'list offers to turn it back on.', 'color:#666'), row);
  }

  // A reopened card has no preview of its own: its head is the list row the host gave.
  function head() {
    return S.sent ? PMC.renderPreview(document, S.sent)
      : node('div', S.reopened ? PMC.listLine(S.reopened) : '', 'font-weight:600');
  }

  async function poll(e) {
    if (stale(e)) return;                              // a poll timer from before Close asks nothing
    const r = await ask({type: 'status', job: S.job});
    if (stale(e)) return;
    const folder = PMC.renderFolder(document, r.folder);
    if (r.type === 'done') { S.done = r; return finished(e); }
    const live = (r.type === 'running' && r.phase === 'agent' && r.stopping !== true) || r.type === 'orphaned';
    const row = node('div');
    if (live) row.appendChild(action('Stop', !S.stopped, () => stop(e)));          // only while the agent runs
    show(head(), PMC.renderStatus(document, r), ...(r.type === 'running' ? [node('div', 'Close keeps this card running; '
      + 'find it again with Cards beside Mark.', 'color:#444')] : []), row, folder,
      ...(S.warn ? [node('div', S.warn, 'color:#a60')] : []), ...(said(r) ? [PMC.renderStatus(document, S.said)] : []));
    if (r.type === 'running') S.timer = setTimeout(() => poll(e), POLL_MS);
  }

  // The host's answer to Stop is shown while the card still runs, and a refusal stays; once the card is recorded as
  // stopped its own line says so, and "Stopping ..." is not shown under it.
  function said(r) { return !!S.said && (S.said.type === 'not-stopped' || (r && (r.type === 'running' || r.type === 'orphaned'))); }

  // Stop, once: the host refuses it after the agent exited (the card is then being checked) and says so.
  async function stop(e) {
    if (S.stopped || !S.job || stale(e)) return;
    S.stopped = true;
    const r = await ask({type: 'stop', job: S.job});
    if (stale(e)) return;
    S.said = r;
    clearTimeout(S.timer);
    poll(e);
  }

  // the finished card with its Copy button; nothing is copied without a trusted click.
  function finished(e) {
    const r = S.done, row = node('div');
    row.appendChild(action(PMC.copyLabel(r), true, () => copy(e)));      // says when it is a shortened view
    if (S.copied) row.appendChild(node('span', S.copied, 'margin-left:6px;color:#444'));
    show(head(), ...(S.reopened ? [node('div', PMC.recordedLine(r), 'color:#444')] : []),   // as recorded
      PMC.renderCard(document, r), PMC.renderFolder(document, r.folder), row,
      ...(S.warn ? [node('div', S.warn, 'color:#a60')] : []), ...(said(null) ? [PMC.renderStatus(document, S.said)] : []));
  }

  // the cards list (any video, the last 20, newest first), from the host's own run folders; a row opens its card.
  async function onCards() {
    const video = watched();
    if (!video) return;
    reset();
    S.video = video;
    const e = S.epoch;
    show(node('div', 'Loading your cards ...'));
    const r = await ask({type: 'jobs'});
    if (stale(e)) return;
    if (r.type !== 'jobs' || !Array.isArray(r.jobs)) return show(PMC.renderStatus(document, r));
    const rows = r.jobs.map(j => {
      const line = node('div', undefined, 'margin:4px 0');
      line.appendChild(action('Open', true, () => reopen(e, j)));
      line.appendChild(node('span', PMC.listLine(j), 'margin-left:6px'));
      return line;
    });
    const back = [];
    if (r.quota_warning === false) {
      const row = node('div');
      row.appendChild(action('Turn the warning back on', true, async () => {
        const s = await ask({type: 'settings', quota_warning: true});
        if (stale(e)) return;
        if (s.extension === 'unreachable' || s.older === true) return show(PMC.renderStatus(document, s));
        show(node('div', s.type === 'settings' && s.quota_warning === true
          ? 'The warning before a third running card is on again.' : 'Could not turn it on: ' + (s.error || 'no answer')));
      }));
      back.push(node('div', 'The warning before a third running card is off.', 'color:#444;margin-top:8px'), row);
    }
    show(node('div', rows.length ? 'Your last ' + rows.length + ' card' + (rows.length === 1 ? '' : 's')
      + ' on this machine, newest first (YouTube\'s page can read what this panel shows):'
      : 'No cards on this machine yet.', 'font-weight:600'), ...rows, ...back);
  }

  function reopen(e, row) {
    if (stale(e) || !row || typeof row.job !== 'string') return;
    S.reopened = row; S.job = row.job; S.sent = null; S.done = null; S.stopped = false; S.said = null;
    poll(e);
  }

  async function copy(e) {
    if (!S.done || stale(e)) return;
    const t = PMC.cardText(S.sent, S.done);
    const clip = typeof navigator === 'object' && navigator && navigator.clipboard;
    let said;
    if (!clip || typeof clip.writeText !== 'function') said = 'Could not copy: this page gives no clipboard access.';
    else {
      try { await clip.writeText(t); said = PMC.copiedText(S.done); } catch (err) {
        said = 'Could not copy: ' + String(err && err.message || err || 'the clipboard refused').replace(/\.$/, '') + '.';
      }
    }
    if (stale(e)) return;
    S.copied = said;
    finished(e);
  }

  // ---- on-screen captions ----
  // this tab's recorder follows the current video from page load; a new video (navigation) starts a new one and
  // drops the old one's captions. Close and Mark never touch it.
  function follow() {
    const video = watched();
    if (!CAP || !video) { if (cap) cap.C.detach(); cap = null; return; }
    if (!cap || cap.video !== video) {
      if (cap) cap.C.detach();
      cap = {video, C: CAP.capture(document, window, video)};
    }
    cap.C.tick();
  }

  function markId() {
    const b = new Uint8Array(8);
    crypto.getRandomValues(b);
    return Array.from(b, x => x.toString(16).padStart(2, '0')).join('');
  }
  function titleText() {                               // the clean-up's only other evidence; never used to name anyone
    return String(document.title || '').replace(/ - YouTube$/, '').replace(/\s+/g, ' ').trim().slice(0, 300);
  }
  // the snapshot of this Mark, taken from the recorder's state at the Mark time and never updated afterwards.
  function freeze(video, t) {
    if (!cap || cap.video !== video) return null;
    cap.C.sample();
    const tr = cap.C.rec.track;
    return {snap: CAP.snapshot(cap.C.rec, t, {id: markId(), title: titleText()}), cc: cap.C.captionsOn(),
      restart: cap.C.rec.restart ? Object.assign({}, cap.C.rec.restart) : null,
      uiNotice: tr && typeof tr.ui === 'string' ? tr.ui : null};          // the interface the track was named in
  }

  function captionMark(e, frozen) {
    S.source = 'captions';
    S.proposal = null;                                 // the start proposal is for prepared transcripts only
    if (!frozen) return show(node('div', 'Captions cannot be read on this page.', 'color:#a00'));
    if (!frozen.cc) {                                  // captions off (or no caption box) now: no caption Mark
      return show(node('div', 'Turn on CC to mark this video: the card is built from the captions the player shows '
        + 'while you watch.', 'color:#a00'));
    }
    const s = frozen.snap;
    if (s.track.type === 'translated') {               // YouTube's translation, not what was said
      return show(node('div', 'These captions were translated by YouTube (' + s.track.name + '): the words are '
        + 'YouTube\'s translation, not what was said. Choose the captions in the spoken language, play, then Mark.',
        'color:#a00'));
    }
    if (!s.segments.length) {
      return show(node('div', 'No captions were heard up to this point. Play the video with CC on, then Mark.',
        'color:#a00'));
    }
    S.snap = s;
    S.uiNotice = frozen.uiNotice;
    S.time = s.mark_ms / 1000;                         // every preview and Send of this Mark names its Mark
    S.note = PMC.restartText(frozen.restart);          // the player named or switched the track mid-way
    return preview(e);                                 // no question about the language
  }

  // the speaker for exactly this selection (first, last, greyed-out sentences), or null.
  function speakerFor(span) {
    const k = S.speaker;
    return k && span && k.first === span.first && k.last === span.last && same(span.exclude, k.exclude)
      ? {name: k.name, first: k.first, last: k.last, exclude: k.exclude.slice()} : null;
  }

  function speakerRows(e, busy) {
    if (S.source !== 'captions' || !S.span) return [];
    const who = speakerFor(S.span);
    const out = [node('div', PMC.speakerText(who), 'margin:4px 0;color:#444')];
    const row = node('div');
    if (S.naming) {
      const box = document.createElement('input');
      box.setAttribute('maxlength', String(NAME_MAX));
      box.setAttribute('placeholder', 'who speaks in this selection');
      box.setAttribute('style', 'margin:6px 6px 0 0');
      row.appendChild(box);
      row.appendChild(action('Use for this selection', !busy, () => {
        const name = String(box.value || '').replace(/\s+/g, ' ').trim().slice(0, NAME_MAX);
        if (stale(e) || S.sent || S.pending || !S.span) return;
        S.naming = false;
        S.speaker = name ? {name, first: S.span.first, last: S.span.last,
          exclude: Array.isArray(S.span.exclude) ? S.span.exclude.slice() : []} : null;
        controls(e);
      }));
      row.appendChild(action('Cancel', true, () => { S.naming = false; controls(e); }));
    } else {
      row.appendChild(action('Set speaker', !busy, () => { if (!S.sent) { S.naming = true; controls(e); } }));
      if (who) row.appendChild(action('Clear speaker', !busy, () => { S.speaker = null; controls(e); }));
    }
    out.push(row);
    return out;
  }

  function explainer() {
    if (S.source !== 'captions' || !S.span) return [];
    return PMC.captionLines(S.span, S.harness, pickFor(S.harness)).map(t => node('div', t, 'margin-top:6px;color:#666'));
  }

  function tick() {
    follow();                                        // capture starts with the page, before any Mark
    const video = watched();
    if (S.video && video !== S.video) reset();       // another video or page: drop the panel and any late replies
    if (!video) {
      if (button) button.remove();
      if (cards) cards.remove();
      button = null; cards = null;
      return;
    }
    if (!button) {
      const b = node('button', 'Mark', 'margin:0 8px 0 0;padding:4px 10px;border-radius:4px;border:1px solid #333;'
        + 'background:#ffd400;color:#111;font:600 13px system-ui,sans-serif;cursor:pointer');
      b.addEventListener('click', ev => { ev.stopPropagation(); if (ev.isTrusted !== true) return; b.blur(); onMark(); });
      button = b;
    }
    if (!cards) {                                    // "Cards" beside Mark opens the cards list
      const c = node('button', 'Cards', 'margin:0 8px 0 0;padding:4px 10px;border-radius:4px;border:1px solid #333;'
        + 'background:#fff;color:#111;font:600 13px system-ui,sans-serif;cursor:pointer');
      c.addEventListener('click', ev => { ev.stopPropagation(); if (ev.isTrusted !== true) return; c.blur(); onCards(); });
      cards = c;
    }
    place(cards, BUTTON_AT);                         // placed first, so Mark (prepended next) stays the first button
    place(button, BUTTON_AT);
    if (panel) place(panel, PANEL_AT);
  }

  setInterval(tick, 1000);
  tick();
})();
