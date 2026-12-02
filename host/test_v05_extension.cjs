// Offline tests of the overlay helpers, run by host/test_v05_extension.py with the pinned Node:
//   node host/test_v05_extension.cjs EXTENSION_DIR
// A hand-written minimal DOM stub records every element created; any HTML-parsing property throws.
'use strict';
const assert = require('node:assert/strict');
const path = require('node:path');

const created = [];
class Text {
  constructor(t) { this.nodeType = 3; this.nodeName = '#text'; this.data = String(t); }
  get textContent() { return this.data; }
}
class Element {
  constructor(tag) { this.nodeType = 1; this.nodeName = tag.toUpperCase(); this.childNodes = []; this.attributes = {}; }
  appendChild(c) { assert.ok(c instanceof Element || c instanceof Text, 'only stub nodes may be appended'); this.childNodes.push(c); return c; }
  setAttribute(k, v) { this.attributes[String(k)] = String(v); }
  get textContent() { return this.childNodes.map(c => c.textContent).join(''); }
  set innerHTML(v) { throw new Error('innerHTML used'); }
  set outerHTML(v) { throw new Error('outerHTML used'); }
  insertAdjacentHTML() { throw new Error('insertAdjacentHTML used'); }
}
const doc = {
  createElement(tag) { created.push(String(tag).toLowerCase()); return new Element(String(tag)); },
  createTextNode(t) { return new Text(t); },
};
function walk(n, out = []) { out.push(n); if (n.childNodes) n.childNodes.forEach(c => walk(c, out)); return out; }

const PMC = require(path.join(path.resolve(process.argv[2]), 'lib.js'));
let passed = 0;
function test(name, fn) { fn(); passed += 1; }

test('video id parsing', () => {
  const ok = 'https://www.youtube.com/watch?v=Xy7_Ab-Cd3E';
  assert.equal(PMC.parseVideoId(ok), 'Xy7_Ab-Cd3E');
  assert.equal(PMC.parseVideoId('https://www.youtube.com/watch?v=Qr4-Tu_Vw9z&t=95s&list=X'), 'Qr4-Tu_Vw9z');
  assert.equal(PMC.parseVideoId('https://www.youtube.com/watch?t=1&v=a_b-C9d0E1f'), 'a_b-C9d0E1f');
  for (const bad of ['http://www.youtube.com/watch?v=Xy7_Ab-Cd3E', 'https://m.youtube.com/watch?v=Xy7_Ab-Cd3E',
    'https://youtube.com/watch?v=Xy7_Ab-Cd3E', 'https://www.youtube.com.evil.example/watch?v=Xy7_Ab-Cd3E',
    'https://www.youtube.com/watch?v=Xy7_Ab-Cd3', 'https://www.youtube.com/watch?v=Xy7_Ab-Cd3Ex',
    'https://www.youtube.com/watch?v=Xy7_Ab-Cd3%21', 'https://www.youtube.com/watch?v=Xy7_Ab-Cd3E&v=Qr4-Tu_Vw9z',
    'https://www.youtube.com/shorts/Xy7_Ab-Cd3E', 'https://www.youtube.com/watch', 'https://www.youtube.com/',
    'https://www.youtube.com:8443/watch?v=Xy7_Ab-Cd3E', 'javascript:alert(1)', 'not a url', '', null]) {
    assert.equal(PMC.parseVideoId(bad), null, String(bad));
  }
});

test('only http(s) URLs are links', () => {
  assert.equal(PMC.safeHttpUrl('https://example.org/a b'), 'https://example.org/a%20b');
  assert.equal(PMC.safeHttpUrl('http://example.org/'), 'http://example.org/');
  for (const bad of ['javascript:alert(1)', ' javascript:alert(1)', 'JAVASCRIPT:alert(1)', 'data:text/html,<b>x</b>',
    'file:///etc/passwd', 'vbscript:x', '//example.org/a', 'evidence/1.md', '', null, 42]) {
    assert.equal(PMC.safeHttpUrl(bad), null, String(bad));
  }
});

const HOSTILE = '<script>alert(1)</script>', IMG = '<img src=x onerror=alert(1)>';
const card = {
  id: 'span-1-2', mark_time: '02:58', speaker_label: '1', marked_words: HOSTILE,
  move: {label: 'states', why: IMG}, limits: HOSTILE,
  prompted_by: {status: 'found', explanation: IMG, spans: [{quote: HOSTILE, speaker_label: '0', time: '02:45'}]},
  claims: [{claim: HOSTILE, verdict: 'supported', evidence_statement: IMG, reasoning: HOSTILE,
    sources: [{url: 'javascript:alert(1)', publisher: IMG, date: '2020', passage: HOSTILE, live: 'found'},
              {url: 'https://example.org/report', publisher: 'Example', date: '2021', passage: 'p', live: 'missing'},
              {url: 'data:text/html,<script>x</script>', publisher: '', date: '', passage: 'q', live: 'unconfirmed'}]}],
};

test('hostile card renders as inert text', () => {
  created.length = 0;
  const root = PMC.renderCard(doc, {type: 'done', card, summary: {quotes_ok: 1, quotes_total: 1, problems: 0}});
  const nodes = walk(root);
  const elements = nodes.filter(n => n.nodeType === 1);
  assert.deepEqual([...new Set(created)].sort(), ['a', 'div', 'span']);
  for (const e of elements) {
    assert.ok(['DIV', 'SPAN', 'A'].includes(e.nodeName), e.nodeName);
    for (const k of Object.keys(e.attributes)) assert.ok(['style', 'href', 'target', 'rel'].includes(k), k);
  }
  const links = elements.filter(e => e.nodeName === 'A');
  assert.equal(links.length, 1);
  assert.equal(links[0].attributes.href, 'https://example.org/report');
  assert.equal(links[0].attributes.rel, 'noopener noreferrer');
  const all = root.textContent;
  for (const s of [HOSTILE, IMG, 'javascript:alert(1)', 'data:text/html,<script>x</script>']) assert.ok(all.includes(s), s);
  // the statement sits directly under the verdict
  const claimBox = elements.find(e => e.childNodes.some(c => c.nodeType === 1 && c.textContent === 'Verdict: supported'));
  const kids = claimBox.childNodes.map(c => c.textContent);
  assert.equal(kids[kids.indexOf('Verdict: supported') + 1], 'What the evidence shows and does not show: ' + IMG);
  for (const s of ['found on the live page', 'NOT found on the live page', 'unconfirmed (page could not be read)']) {
    assert.ok(all.includes(s), s);
  }
});

test('preview and status render as text', () => {
  created.length = 0;
  const p = PMC.renderPreview(doc, {speaker_label: '0', inferred: true, mark_time: '08:14', words: HOSTILE, partial: true});
  assert.ok(p.textContent.includes('«0*» at 08:14') && p.textContent.includes(HOSTILE));
  for (const r of [{type: 'failed', reason: IMG, fails: [HOSTILE]}, {type: 'crashed', reason: IMG},
    {type: 'error', error: HOSTILE}, {type: 'running', harness: 'codex', elapsed_s: 12.5}]) {
    const n = PMC.renderStatus(doc, r);
    assert.ok(walk(n).every(x => x.nodeType === 3 || x.nodeName === 'DIV'));
  }
  assert.deepEqual([...new Set(created)].sort(), ['div']);
});

console.log(`extension tests: ${passed} passed`);
