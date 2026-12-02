// Armchair Tracer: service worker. Relays the overlay's request types to the native host, one host process
// per message (runtime.sendNativeMessage). No network requests of its own; the host validates every field again.
// Only the request types in TYPES are relayed; any other type is refused here,
// and the host refuses unknown types too. When Chrome cannot reach the host at all (not installed, cannot start,
// exits at once) the reply says so in a field of its own (bridge: "unreachable", with Chrome's own text), set only
// here, where sendNativeMessage fails, never for a reply the host sent; the panel then names the one command to run.
// every reply this script sends, its own refusals included, carries `worker`: the version written in
// this script (WORKER), never one read from the manifest (after an update Chrome may keep running an older copy of
// this script under the new manifest). It is set after the host's reply is copied, so no host field can stand
// in for it. The panel compares it with its own version and says in plain words when they differ.
'use strict';
const HOST = 'com.armchair_tracer.bridge';      // the native host's name
const WORKER = '0.8';
const TYPES = new Set(['config', 'resolve', 'send', 'status', 'propose', 'proposal', 'stop', 'jobs', 'settings']);

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  const fromWatchPage = sender.id === chrome.runtime.id && sender.tab && sender.frameId === 0
    && sender.origin === 'https://www.youtube.com';
  if (!fromWatchPage || !message || typeof message !== 'object' || !TYPES.has(message.type)) {
    sendResponse({type: 'error', error: 'extension: request refused', worker: WORKER});
    return false;
  }
  chrome.runtime.sendNativeMessage(HOST, message).then(
    reply => sendResponse(Object.assign({}, reply && typeof reply === 'object' ? reply
      : {type: 'error', error: 'bridge: empty reply'}, {worker: WORKER})),
    err => {
      const said = String(err && err.message || err);
      sendResponse({type: 'error', error: 'bridge: ' + said, bridge: 'unreachable', chrome: said, worker: WORKER});
    });
  return true;  // the reply is sent asynchronously
});
