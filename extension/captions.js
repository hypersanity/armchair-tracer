// Armchair Tracer: the caption recorder (on-screen captions). Loaded before content.js.
// it reads only the caption text the watch page's own player (#movie_player) is drawing, from this content script's
// isolated world: no page script, no request for caption tracks or the transcript panel, no click on CC (the viewer
// turns captions on). It keeps, in memory for this tab and this video only, the caption blocks shown while the
// video played and the stretches of video time that verifiably played (a clock that advances as wall time allows, not
// paused, not seeking, no advert); a stretch heard twice counts once, merged by player time. At Mark,
// snapshot() freezes the words heard by then, each with an estimated start; a word counts as heard only when its
// estimated start + MARGIN_MS is at or before the Mark and inside a heard stretch; stretches not heard are typed gaps.
// the snapshot is the only thing that leaves this script, and only on the viewer's own actions (preview, Send).
// Times inside the recorder are seconds (the player's clock); the snapshot uses whole milliseconds, so the host can
// check every rule with integers. markMs() is the one Mark clock: the player's time rounded down to the
// millisecond, used for the snapshot and every caption preview and Send of that Mark; captionsOn() is true only
// while CC is pressed on and the caption box is bound; a known track change starts a new caption history (restart,
// kept for the panel to say), so a snapshot never mixes tracks; a stretch not heard is split where its cause changes
// (not played, played with CC off, played without trusted timing), each part its own gap.
// after a landing (a jump in the clock), timing and coverage resume at the first fresh, non-empty dialogue block
// (never at an empty caption frame or the settings notice), so the job, status, preview and Copy name that one time.
// A line first shown inside a landing's window stays untrusted when it is drawn again, until another text is shown.
// the settings notice (where the player names the track) is found by its structure, never by its words, id, lang or
// position: a caption window of class ytp-caption-window-top whose segments hold an svg element (the gear) is the
// notice, in any interface language; its whole text is never caption text, its first line is the track name, and the
// rest of the caption box (the dialogue windows) is read as dialogue. kind(name, english) is the one naming rule (the
// host's captions.track_kind): ">>" translated (refused, in any interface); a name ending " (auto-generated)" or
// " (automatisch erzeugt)" auto-generated; any other name the uploader's ("creator") only while the interface is
// English (document.documentElement.lang "en" or "en-..."), otherwise "named": named, but not classified. The
// snapshot (version 2) carries {name, type}, or no name ("not named"). Captions in any language are recorded.
// Format characters other than U+200C and U+200D are removed from caption text and the title, and control characters
// and lone surrogates become a space, so one stray character never refuses a Mark and never fuses two words. Every
// limit says what it cut: the snapshot's "limited" lists "words", "bytes", "blocks" (the oldest blocks are dropped
// when 20,000 are kept) and "token" (a word cut to 200 characters, by code points).
(function (root) {
  'use strict';
  const MARGIN_MS = 1000;        // estimated start + 1 s <= Mark (player clock)
  const LAND_S = 1.0;            // after a jump in the clock, a caption change sooner than this is the landing's block
  const RESUME_TOL_S = 0.25;     // a pause and a resume within this of each other are the same position
  const STEP_SLACK_S = 0.5;      // a clock step larger than rate x wall time + this is a jump
  const BACK_TOL_S = 0.05;       // a clock step back larger than this is a jump
  const FIRST_RATE = 2.8;        // words per second for the first two blocks of a heard stretch
  const MIN_RATE = 1.0, MAX_RATE = 6.0;
  const SAME_BLOCK_S = 1.0;      // a block shown again within this of its start, with the same text, is that block
  const SHOWN_MAX_S = 12.0;      // a block seen mid-way (after a jump) up to this after a known start is that block
  const MAX_WORDS = 6000;        // a snapshot keeps at most the last 6,000 heard words
  const MAX_BLOCKS = 20000;      // blocks kept per video in memory
  const MAX_BYTES = 480000;      // the segments of one snapshot, as JSON (the host allows 512 KiB in all)
  const TOKEN_MAX = 200;         // characters in one caption token
  const TITLE_MAX = 300;
  const LIMITS = ['words', 'bytes', 'blocks', 'token'];   // the snapshot's "limited", in this order (the host's)
  const FORMAT = /(?![\u200C\u200D])\p{Cf}/gu;    // format characters but the two joiners are removed
  const CONTROL = /[\p{Cc}\p{Cs}]/gu;              // control characters and lone surrogates become a space
  const AUTO = [' (auto-generated)', ' (automatisch erzeugt)'];   // the two forms seen; the host's AUTO
  const NAME_MAX = 80;
  const SEL = {player: '#movie_player', video: 'video.html5-main-video', box: '.ytp-caption-window-container',
    segment: '.ytp-caption-segment', line: '.caption-visual-line', cc: '.ytp-subtitles-button',
    win: '.caption-window', top: 'ytp-caption-window-top'};

  function recorder(video) {
    return {video, blocks: [], played: [], ccon: [], covered: [], run: null, ccrun: null, cov: null, hold: null,
      guard: null, landSeen: new Set(), shown: null, track: null, epoch: 0, observed: 0, cutBlocks: false, restart: null};
  }

  // ---- intervals (seconds) ----
  function addInterval(list, a, b) { if (b > a) list.push([a, b]); }
  function union(list) {
    const xs = list.slice().sort((p, q) => p[0] - q[0]), out = [];
    for (const [a, b] of xs) {
      if (out.length && a <= out[out.length - 1][1]) out[out.length - 1][1] = Math.max(out[out.length - 1][1], b);
      else out.push([a, b]);
    }
    return out;
  }
  function closed(R) {             // every list with its open stretch closed at its last confirmed time
    const add = (list, open) => open ? list.concat([[open.a, open.b]]) : list;
    return {played: union(add(R.played, R.run)), ccon: union(add(R.ccon, R.ccrun)), covered: union(add(R.covered, R.cov))};
  }
  function inside(list, x) {       // x inside one interval of a union
    return list.some(([p, q]) => p <= x && x <= q);
  }

  function endRun(R) {
    if (R.run) addInterval(R.played, R.run.a, R.run.b);
    if (R.ccrun) addInterval(R.ccon, R.ccrun.a, R.ccrun.b);
    if (R.cov) addInterval(R.covered, R.cov.a, R.cov.b);
    R.run = R.ccrun = R.cov = null;
  }
  // A jump in the clock (a seek, a step it cannot have played, an advert, a new element, CC switched on): the block on
  // screen now and any shown sooner than LAND_S after it have no trusted start.
  function land(R, t) { R.guard = {t}; R.landSeen = new Set(); }
  // caption text and the title as kept: format characters other than U+200C/U+200D removed, spaces collapsed.
  // a control character or a lone surrogate is a space first (never removed: 1990<U+0096>2000 stays two words).
  function clean(x) { return String(x).replace(CONTROL, ' ').replace(FORMAT, '').replace(/\s+/g, ' ').trim(); }

  // ---- one observation of the player ----
  // o = {t, wall (ms), paused, seeking, ad, rate, cc (true | false | null: no button), ok (the bound player and video
  // are still the page's single watch player and its main video), lines (the caption lines shown) or undefined when
  // not read}
  function observe(R, o) {
    R.observed += 1;
    const active = o.ok && !o.paused && !o.seeking && !o.ad && typeof o.t === 'number' && Number.isFinite(o.t);
    const cc = o.ok && o.cc !== false;
    if (R.run) {                                   // does the clock continue from the last confirmed time?
      const dm = o.t - R.run.b, dw = Math.max(0, (o.wall - R.run.wall) / 1000);
      const cont = !o.seeking && Number.isFinite(o.t) && dm >= -BACK_TOL_S
        && dm <= Math.max(R.run.rate, o.rate || 1) * dw + STEP_SLACK_S;
      if (cont) {
        R.run.b = Math.max(R.run.b, o.t); R.run.wall = o.wall; R.run.rate = o.rate || 1;
        if (R.ccrun) R.ccrun.b = R.run.b;
        if (R.cov) R.cov.b = R.run.b;
      } else { endRun(R); R.hold = null; land(R, o.t); }
    }
    if (R.run && !active) {                        // stopped: a pause keeps the position, anything else is a jump
      const pause = o.ok && o.paused && !o.seeking && !o.ad;
      R.hold = pause ? {t: R.run.b, cov: !!R.cov, cc: !!R.ccrun} : null;
      endRun(R);
      if (!pause) land(R, o.t);
    } else if (!R.run && !active && (o.seeking || o.ad || !o.ok
        || (R.hold && Number.isFinite(o.t) && Math.abs(o.t - R.hold.t) > RESUME_TOL_S))) {
      R.hold = null; land(R, o.t);                 // moved while stopped (a seek while paused, an advert)
    }
    if (!R.run && active) {
      if (R.hold && Math.abs(o.t - R.hold.t) <= RESUME_TOL_S) {   // resume at the same position: no landing
        R.run = {a: R.hold.t, b: Math.max(o.t, R.hold.t), wall: o.wall, rate: o.rate || 1};
        if (R.hold.cc && cc) R.ccrun = {a: R.run.a, b: R.run.b};
        if (R.hold.cov && cc && !R.guard) R.cov = {a: R.run.a, b: R.run.b};
      } else {
        if (!R.hold || Math.abs(o.t - R.hold.t) > RESUME_TOL_S) land(R, o.t);
        R.run = {a: o.t, b: o.t, wall: o.wall, rate: o.rate || 1};
      }
      R.hold = null;
    }
    if (R.run && !cc) {                            // captions off: the video plays, nothing is captured
      if (R.ccrun) addInterval(R.ccon, R.ccrun.a, R.ccrun.b);
      if (R.cov) addInterval(R.covered, R.cov.a, R.cov.b);
      R.ccrun = R.cov = null;
      R.ccWasOff = true;
    } else if (R.run && cc && !R.ccrun) {
      R.ccrun = {a: R.run.b, b: R.run.b};
      if (R.ccWasOff) land(R, o.t);                // CC switched on while playing
      R.ccWasOff = false;
    }
    if (Array.isArray(o.lines)) caption(R, o, active && cc);
    if (R.run && R.ccrun && !R.cov && !R.guard) R.cov = {a: R.run.b, b: R.run.b};
  }

  // the CC settings notice ("German (auto-generated)" over "Click ⚙ for settings") names the track; it is never
  // dialogue. It is found by structure (read() below), so dialogue is never dropped for what it says.
  // kind() is the host's captions.track_kind, the same rule: the type words "creator" (the uploader's) and
  // "auto-generated" are given only where the name says so; a plain name read with a non-English interface is "named".
  function english(ui) { return /^en(-|$)/i.test(String(ui || '')); }
  function kind(name, en) {
    if (!name) return 'not named';
    if (name.includes('>>')) return 'translated';
    if (AUTO.some(a => name.endsWith(a) && name.length > a.length)) return 'auto-generated';
    return en ? 'creator' : 'named';
  }
  // ">>" is tested before the length bound (an over-long translated name is still translated, cut to
  // NAME_MAX for the record and refused at Mark); any other name that cannot be used (empty, longer than NAME_MAX)
  // gives the unusable track {name: '', type: 'not named'}, which starts a new history (setTrack) once.
  function named(name, ui) {        // a notice's first line as the track
    const n = clean(name);
    if (n.includes('>>')) return {name: Array.from(n).slice(0, NAME_MAX).join(''), type: 'translated', ui: String(ui || '')};
    return n && n.length <= NAME_MAX ? {name: n, type: kind(n, english(ui)), ui: String(ui || '')}
      : {name: '', type: 'not named', ui: String(ui || '')};
  }

  // a known track change starts a new caption history: the words kept so far belong to another track (or to none
  // the player named), so they are dropped, and timing restarts at a fresh block. The same track named again (CC off
  // and on) changes nothing. Restart says when and from which name, for the panel.
  function setTrack(R, n, t) {
    if (R.track && R.track.name === n.name) return;   // the same name (or the same unreadable notice) changes nothing
    if (R.track || R.blocks.length) {
      R.restart = {t, name: n.name, before: R.track ? R.track.name : ''};
      R.blocks = []; R.covered = []; R.cov = null; R.epoch += 1; R.cutBlocks = false;
      land(R, t);
    }
    R.track = n;
  }

  function tokens(text) {           // a word longer than TOKEN_MAX code points is cut there, and says so
    let cut = false;
    const words = text.split(/\s+/).filter(Boolean).map(w => {
      const cs = Array.from(w);
      if (cs.length <= TOKEN_MAX) return w;
      cut = true;
      return cs.slice(0, TOKEN_MAX).join('');
    });
    return {words, cut};
  }

  function caption(R, o, live) {
    if (o.ok && !o.ad) {                           // each notice on screen names the track (setTrack);
      for (const x of Array.isArray(o.notices) ? o.notices : []) {   // a notice is never dialogue and never ends a
        setTrack(R, named(x, o.ui), o.t);          // landing, with or without dialogue beside it (also unusable)
      }
    }
    const lines = o.lines.map(clean).filter(Boolean);
    const text = lines.join(' ');
    const change = !R.shown || R.shown.text !== text;
    if (!change) return;
    R.shown = {text, t: o.t};
    if (!text || o.ad || !o.ok) return;            // an empty frame, an advert's text, a player not bound: never kept
    let fresh = live && (!R.guard || o.t >= R.guard.t + LAND_S);
    if (R.guard && !fresh) R.landSeen.add(text);  // shown while the landing guard holds
    else if (fresh && R.guard && R.landSeen.has(text)) fresh = false;   // drawn again, it is still the landing's
    if (fresh && R.guard) {                        // the first fresh dialogue block well after a landing: trust and
      R.guard = null;                              // coverage start here (an empty frame or the notice never ends it)
      if (R.run && R.ccrun) R.cov = {a: o.t, b: Math.max(o.t, R.run.b)};
    }
    const trusted = fresh && !R.guard;
    const same = R.blocks.find(b => b.text === text && (trusted
      ? Math.abs(b.t - o.t) <= SAME_BLOCK_S
      : b.t - SAME_BLOCK_S <= o.t && o.t <= b.t + SHOWN_MAX_S));
    if (same) {
      if (trusted && !same.trusted) { same.trusted = true; same.t = o.t; }   // a replay gives a start it lacked
      return;
    }
    if (R.blocks.length >= MAX_BLOCKS) { R.blocks.shift(); R.cutBlocks = true; }   // the oldest goes, and says so
    const tk = tokens(text);
    R.blocks.push({text, words: tk.words, cut: tk.cut, t: o.t, trusted});
  }

  // ---- estimated word starts at a Mark ----
  function ms(x) { return Math.round(x * 1000); }
  // the one Mark clock: whole milliseconds, rounded down; a millionth of a millisecond (one nanosecond) is
  // added before rounding down, so a time at most about a nanosecond below a whole millisecond (a binary fraction such
  // as 90.000999999) counts as that millisecond; anything further below counts as the millisecond before.
  function markMs(t) { return Math.floor(t * 1000 + 1e-6); }

  // [a, b] (ms) not heard as captions, split where its cause changes: not played (skipped), played with CC off
  // (captions off), played with CC on but without trusted caption timing (timing not known); each part is one gap.
  function causes(I, a, b) {
    const why = x => !inside(I.played, x) ? 'skipped' : !inside(I.ccon, x) ? 'captions off' : 'timing not known';
    if (b <= a) return [{from_ms: a, to_ms: b, reason: why(a / 1000)}];
    const cuts = new Set([a, b]);
    for (const list of [I.played, I.ccon]) {
      for (const [x, y] of list) for (const c of [ms(x), ms(y)]) if (c > a && c < b) cuts.add(c);
    }
    const pts = [...cuts].sort((p, q) => p - q), out = [];
    for (let i = 0; i + 1 < pts.length; i++) {
      const reason = why((pts[i] + pts[i + 1]) / 2000);
      const last = out[out.length - 1];
      if (last && last.reason === reason) last.to_ms = pts[i + 1];
      else out.push({from_ms: pts[i], to_ms: pts[i + 1], reason});
    }
    return out;
  }

  // The snapshot at Mark time M (seconds): the words heard by then, per heard segment, in source order; the gaps
  // between segments, typed. Pure: it changes nothing in the recorder, and no later observation changes it.
  function snapshot(R, M, extra) {
    const I = closed(R);
    const Mms = ms(M);
    const blocks = R.blocks.filter(b => b.trusted && b.t <= M).sort((p, q) => p.t - q.t);
    const segs = [], from = new Map();          // each block sent, and the block it came from
    for (const [a, b] of I.covered) {
      if (a > M) continue;
      const end = Math.min(b, M);
      const inside = blocks.filter(x => x.t >= a && x.t <= end);
      let before = 0;
      const out = [];
      inside.forEach((blk, i) => {
        let rate = FIRST_RATE;
        if (i >= 2) rate = before / Math.max(blk.t - inside[0].t, 1e-6);
        rate = Math.min(MAX_RATE, Math.max(MIN_RATE, rate));
        const next = i + 1 < inside.length ? inside[i + 1].t : null;   // the successor, shown by M
        const words = [];
        blk.words.forEach((w, j) => {
          let e = blk.t + j / rate;
          if (next !== null) e = Math.min(e, next);                  // monotone in source order
          const em = ms(e);
          if (em + MARGIN_MS <= Mms && em + MARGIN_MS <= ms(end)) words.push([w, em]);
        });
        before += blk.words.length;
        if (words.length) { const x = {t_ms: ms(blk.t), words}; from.set(x, blk); out.push(x); }
      });
      if (out.length) segs.push({from_ms: ms(a), to_ms: ms(end), blocks: out});
    }
    // at most MAX_WORDS words, the latest ones (said in the snapshot: limited)
    let n = segs.reduce((k, s) => k + s.blocks.reduce((m, x) => m + x.words.length, 0), 0);
    const cut = new Set();
    while (n > MAX_WORDS && segs.length) {
      const s = segs[0], x = s.blocks[0], k = Math.min(x.words.length, n - MAX_WORDS);
      x.words.splice(0, k); n -= k; cut.add('words');
      if (!x.words.length) s.blocks.shift();
      if (!s.blocks.length) segs.shift();
      else s.from_ms = Math.max(s.from_ms, s.blocks[0].t_ms);
    }
    // and at most MAX_BYTES of JSON (the host refuses more than captions.MAX_BYTES, 512 KiB)
    const size = () => new TextEncoder().encode(JSON.stringify(segs)).length;
    while (segs.length && size() > MAX_BYTES) {
      const s = segs[0];
      s.blocks.shift(); cut.add('bytes');
      if (!s.blocks.length) segs.shift();
      else s.from_ms = Math.max(s.from_ms, s.blocks[0].t_ms);
    }
    if (R.cutBlocks) cut.add('blocks');
    if (segs.some(s => s.blocks.some(x => from.get(x).cut))) cut.add('token');
    const gaps = [];
    for (let k = 1; k < segs.length; k++) gaps.push(...causes(I, segs[k - 1].to_ms, segs[k].from_ms));
    const x = extra || {};
    return {v: 2, id: String(x.id || ''), video_id: R.video, mark_ms: Mms, limited: LIMITS.filter(c => cut.has(c)),
      track: R.track ? {name: R.track.name, type: R.track.type} : {name: '', type: 'not named'},
      title: Array.from(clean(x.title || '')).slice(0, TITLE_MAX).join(''),
      segments: segs, gaps};
  }

  // ---- the DOM: the watch page's own player only ----
  function single(doc, sel) { const l = doc.querySelectorAll(sel); return l.length === 1 ? l[0] : null; }

  // what the caption box shows, split by structure: {lines: the dialogue's visual lines (strings, across every
  // window that is not a notice), notices: the name of each notice window}. A notice window is a caption window
  // of class ytp-caption-window-top whose segments hold an svg element (YouTube's gear); its id, lang, position and
  // words are never used. Only shown segments are read. The name is the first non-empty line
  // that holds no svg and comes before the first line that holds one (the gear line); otherwise the notice names
  // nothing ('').
  function read(box, win) {
    const byLine = [], notes = new Map();
    for (const s of box.querySelectorAll(SEL.segment)) {
      if (!s.getClientRects().length) continue;
      const cs = win.getComputedStyle(s);
      if (cs.visibility !== 'visible' || cs.display === 'none') continue;
      if (typeof s.checkVisibility === 'function' && !s.checkVisibility({opacityProperty: true, visibilityProperty: true})) continue;
      const w = s.closest(SEL.win);
      const text = String(s.innerText !== undefined ? s.innerText : s.textContent).replace(/\s+/g, ' ').trim();
      if (w && w.classList.contains(SEL.top) && w.querySelector('svg')) {   // the notice: never caption text
        if (!notes.has(w)) notes.set(w, []);
        const rows = notes.get(w), key = s.closest(SEL.line) || s.parentNode;
        let row = rows.find(r => r.key === key);
        if (!row) { row = {key, words: [], gear: false}; rows.push(row); }
        row.words.push(text);
        if (s.querySelector('svg')) row.gear = true;   // the gear line
        continue;
      }
      const key = s.closest(SEL.line) || s.parentNode;
      let row = byLine.find(r => r.key === key);
      if (!row) { row = {key, words: []}; byLine.push(row); }
      row.words.push(text);
    }
    const join = rows => rows.map(r => r.words.filter(Boolean).join(' ')).filter(Boolean);
    const name = rows => {                             // a line before the gear line, holding no svg
      const g = rows.findIndex(r => r.gear);
      return join(g < 0 ? [] : rows.slice(0, g))[0] || '';
    };
    return {lines: join(byLine), notices: [...notes.values()].map(name)};
  }

  function ccState(player) {
    const b = player.querySelectorAll(SEL.cc);
    if (b.length !== 1) return null;
    const p = b[0].getAttribute('aria-pressed');
    return p === 'true' ? true : p === 'false' ? false : null;
  }

  // A capture for one tab: bind() (again) whenever the page's single watch player, its main video or its caption box
  // is not the one observed; every video event, caption change and tick is an observation.
  function capture(doc, win, video) {
    const C = {rec: recorder(video), bound: null};
    const now = () => (win.performance && typeof win.performance.now === 'function' ? win.performance.now() : Date.now());
    const EVENTS = ['play', 'playing', 'pause', 'seeking', 'seeked', 'ratechange', 'timeupdate', 'waiting', 'ended'];
    const NEW_MEDIA = ['emptied', 'loadstart', 'loadedmetadata'];   // the element loads other media: a new element
    function state(withLines) {
      const b = C.bound;
      const ok = !!b && valid();
      const v = b && b.video;
      const o = {t: v ? Number(v.currentTime) : NaN, wall: now(), paused: !v || v.paused === true,
        seeking: !!v && v.seeking === true, ad: !!b && (b.player.classList.contains('ad-showing')
          || !!b.player.querySelector('.ad-showing')), rate: v && Number.isFinite(v.playbackRate) ? v.playbackRate : 1,
        cc: b ? ccState(b.player) : null, ok};
      if (withLines && ok && b.box) {
        const r = read(b.box, win);
        o.lines = r.lines; o.notices = r.notices;
        o.ui = doc.documentElement && typeof doc.documentElement.lang === 'string' ? doc.documentElement.lang : '';
      }
      return o;
    }
    function valid() {
      const b = C.bound;
      const player = single(doc, SEL.player);
      if (!b || player !== b.player || !player.isConnected) return false;
      const vids = player.querySelectorAll(SEL.video);
      if (vids.length !== 1 || vids[0] !== b.video || String(b.video.currentSrc || '') !== b.src) return false;
      const box = player.querySelectorAll(SEL.box);
      return (box.length === 1 ? box[0] : null) === b.box;
    }
    function unbind() {
      const b = C.bound;
      if (!b) return;
      EVENTS.forEach(k => b.video.removeEventListener(k, b.onEvent));
      NEW_MEDIA.forEach(k => b.video.removeEventListener(k, b.onMedia));
      if (b.mo) b.mo.disconnect();
      C.bound = null;
    }
    function bind() {
      if (C.bound && valid()) return true;
      const had = !!C.bound;
      unbind();
      const player = single(doc, SEL.player);
      if (!player) return false;
      const vids = player.querySelectorAll(SEL.video);
      if (vids.length !== 1) return false;
      const boxes = player.querySelectorAll(SEL.box);
      const b = {player, video: vids[0], box: boxes.length === 1 ? boxes[0] : null, src: String(vids[0].currentSrc || '')};
      b.onEvent = () => observe(C.rec, state(true));
      b.onMedia = () => { observe(C.rec, Object.assign(state(false), {ok: false})); bind(); };
      EVENTS.forEach(k => b.video.addEventListener(k, b.onEvent));
      NEW_MEDIA.forEach(k => b.video.addEventListener(k, b.onMedia));
      if (b.box && typeof win.MutationObserver === 'function') {
        b.mo = new win.MutationObserver(() => observe(C.rec, state(true)));
        b.mo.observe(b.box, {childList: true, subtree: true, characterData: true});
      }
      C.bound = b;
      const o = state(true), R = C.rec;
      if (had || R.observed) observe(R, Object.assign({}, o, {ok: false}));   // a new element: the old stretch ends
      // Attach: what is on screen now has no trusted start. Paused with the captions drawn, playing on from here trusts
      // the next caption change; paused with nothing drawn, or playing already, is a landing.
      const shown = Array.isArray(o.lines) ? o.lines : [];
      R.shown = {text: shown.map(clean).filter(Boolean).join(' '), t: o.t};
      for (const x of Array.isArray(o.notices) ? o.notices : []) {   // a notice on screen at attach still names
        setTrack(R, named(x, o.ui), o.t);                             // the track (the same rule as caption())
      }
      R.hold = o.paused ? {t: o.t, cov: false, cc: false} : null;
      const drawn = shown.length || (Array.isArray(o.notices) && o.notices.length);   // a notice is drawn too
      if (!o.paused || !drawn) land(R, o.t);
      return true;
    }
    function tick() { if (bind()) observe(C.rec, state(true)); }
    C.tick = tick;
    C.detach = unbind;
    C.sample = () => { bind(); const o = state(true); observe(C.rec, o); return o; };
    // at Mark, CC must be pressed on and the caption box bound now, whatever was heard before.
    C.captionsOn = () => !!C.bound && valid() && !!C.bound.box && ccState(C.bound.player) === true;
    bind();
    return C;
  }

  const API = {recorder, observe, snapshot, capture, read, kind, english, clean, markMs, MARGIN_MS, MAX_WORDS, LAND_S};
  if (typeof module === 'object' && module && module.exports) module.exports = API;
  else root.PMC_CAPTIONS = API;
})(globalThis);
