# Armchair Tracer: details

Everything the [README](../README.md) leaves out: troubleshooting, the doctor, uninstalling, running cards, what a card records, what each file does and the tests.

## Install, step by step

- **Terminal in the folder.** Open Terminal (Applications → Utilities), type `cd ` (with a space), drag the folder from Finder into the window and press Return. Then type the command.
- **Codex.** OpenAI's page for the Codex command-line program (learn.chatgpt.com/docs/codex/cli) gives three ways to get it: its standalone installer for macOS, npm (`npm install -g @openai/codex`, which needs Node) or Homebrew. Log it in with ChatGPT (`codex login`). Log Codex in with ChatGPT, not with an API key: with an API key every card would be a paid API call.
- **The ChatGPT app's own Codex.** If no `codex` is on the Terminal's `PATH` but the ChatGPT or Codex app carries its own, install prints the exact command to use it (`python3 host/install.py install --codex "<path>"`), and the double-click file asks once instead. Install never starts the app's Codex unasked. OpenAI's troubleshooting page names the app's program `/Applications/Codex.app/Contents/Resources/codex`; in the ChatGPT app it is named by the `codex-package.json` of its `Contents/Resources/codex-cli` folder. How the app's own Codex is logged in is not known here.
- **If you use more than one Chrome profile**, load the extension and press Mark in the same one. The bridge is set up for your Mac user, but an extension is loaded into one Chrome profile; a Mark works only in the profile that has the extension.
- **The extension's ID** is `imogkchpcnijmneihalmmhncgiodifcb` on every Mac (it comes from the public key in `extension/manifest.json`); install prints it and refuses a key that gives another ID. It is a name, not a proof of where the folder came from.
- **What install writes** (for this Mac user only; nothing about your Mac goes into the folder): Chrome's native-messaging manifest `~/Library/Application Support/Google/Chrome/NativeMessagingHosts/com.armchair_tracer.bridge.json`, and in `~/Library/Application Support/armchair-tracer/` the record of where Codex (and the Node an npm Codex needs) is (`install.json`) and what install created (`footprint.json`). Then it runs the doctor.
- **macOS and the double-click file.** macOS may refuse to open `install.command` the first time, because it is not signed by an identified developer. Apple's steps for macOS Sequoia 15: System Settings → Privacy & Security → Security → Open Anyway, then your login password (for later macOS versions they are not checked here). Since macOS Sequoia, Control-click → Open no longer overrides this. Read `install.command` before you allow it (it runs `/usr/bin/python3 host/install.py install --finder` and nothing else), or type the command in Terminal instead. This project never asks you to remove the download mark from a file.
- **Command Line Tools.** The helper runs on the `python3` that comes with Apple's Command Line Tools. Without them, macOS offers to install them the first time `python3` runs; or run `xcode-select --install`.

## The doctor

`python3 host/install.py check` (install runs it too) prints one line per item, PASS, WARN or FAIL; every FAIL line ends with the next step. It writes nothing and starts no card.

- *python*: the `python3` Chrome finds, 3.9 or newer.
- *folder*: a WARN when the folder lies inside Desktop, Documents or Downloads (macOS may stop a program Chrome starts from reading there).
- *manifest*: Chrome's manifest is there, starts this folder's helper and allows this extension's ID.
- *host*: the helper starts with Chrome's minimal settings and answers.
- *older version*: only when an install from before the rename (Podcast mark card) is still on this Mac. It is a WARN that names the one command that removes it (that folder's own uninstall); this install never removes another program's files.
- *harness codex*: the Codex recorded at install is still there, with the Node it needs.
- *codex codex*: Codex's version (0.171.0 expected; another version is a WARN) and whether the default model is in the list Codex offers (`codex --version` and `codex debug models`, which may use the network as Codex does).
- *harness claude*, *claude claude*: Claude Code is not offered in this version (below). Whatever is found about it is a PASS or a WARN, never a FAIL.

## The doctor passes but the panel says the bridge cannot start

The doctor cannot see Chrome. Check, in this order: the extension is loaded in the Chrome profile you use (Google Chrome itself, not another browser); the YouTube tab was reloaded after the extension was loaded; the ID on `chrome://extensions` is `imogkchpcnijmneihalmmhncgiodifcb`; the folder was not moved since install. The panel shows Chrome's own words in a smaller line; paste them when you ask for help.

**After a change:** run install again after updating Codex or Node or moving the folder; reload the extension on `chrome://extensions` after updating the folder, then reload the YouTube tabs. When the panel says Chrome is still running an older part of the extension, quit Google Chrome completely and open it again; if Armchair Tracer is then missing on `chrome://extensions`, press Load unpacked again; then reload the tab.

## Uninstall

`python3 host/install.py uninstall`, or double-click `uninstall.command`. It removes exactly what install wrote and created, one line each: Chrome's manifest when it starts this folder's helper, `install.json`, `footprint.json`, `settings.json`, the `armchair-tracer` folder when it is then empty, and the folders install created for Chrome when they are empty. Then remove the extension on `chrome://extensions`. Your cards (the folder's `runs/`) are left; the way back is to install again. Codex and its login are not touched.

When the bridge now runs from another folder (you installed from there after this one), uninstall from this folder removes nothing, says how to remove that bridge (or, when that folder is gone, how to finish from here) and ends "Not done".

**Remove your cards** (never part of uninstall): `python3 host/install.py remove-cards` names the folder and how many cards it holds, asks "Are you sure you want to remove all cards?" and removes them only when you type `yes` in Terminal. It refuses while a card is still running.

**An install from before the rename** (Podcast mark card, up to version 0.7e.1) used the bridge name `com.podcast_evidence.mark_card` and the folder `~/Library/Application Support/podcast-mark-card`. Armchair Tracer never reads, changes or removes them; its doctor names the command that does (`python3 "<that folder>/host/install.py" uninstall`). The extension keeps the same ID, so remove the old one on `chrome://extensions` before you load this one.

## Running cards

- **Stop** ends a card's agent while it runs; the card is then recorded as stopped. Once the agent has finished, its card is being checked and Stop is no longer offered. Stopping does not give back what the agent already used of your plan.
- **Close keeps a card running.** Close, a reload or leaving the video never stops a card.
- **Cards** lists the last 20 cards of this Mac from any video, newest first; Open shows a card as it was recorded. YouTube's page can read what the panel shows.
- **Several cards at once** are allowed. From the third running card on, the panel asks for one more click, because each running card uses your plan's quota at the same time; the box "Don't show this again" turns that off.
- **Model and effort**: the panel offers the models `codex debug models` lists and each model's efforts (never "ultra", which hands work to sub-agents); your last choice is remembered.
- **Times** are written `05:40` below one hour and `1:41:30` from one hour on.

## Captions

- Only the captions your own player shows are read, and only while the tab is open: no request for caption tracks or the transcript, no click on CC. Turn CC on yourself.
- Only video time that played counts as heard. Mark keeps the words heard by then (at most the last 6,000 words); Send gives the agent the selected words and the captions heard before them, and the video's ID. The Mark's time is rounded down to the whole millisecond: a millionth of a millisecond is added first, so a time a nanosecond below a whole millisecond counts as that millisecond.
- A stretch not heard as captions shows as its own line (for example `[skipped 00:42–01:15]`); the agent may never join its two sides. Caption timing is estimated and the card says so.
- Captions carry no speakers: every line is «–». You may name a speaker by hand for the selection shown.
- Any language written with spaces between words works; a track YouTube translated automatically is refused. Quotes stay in the caption language; the card's own text is English.

## What a card records

Each run folder (`runs/bridge/<id>/`) holds the job, the card and the helper's check. `made_with` in `request.json` and `final.json` records the product's name and version, the extension's version, the harness and its version, the model and the effort asked for (Codex does not report which model answered), hashes of the harness entry, of what was sent and of the instructions, the date and time, the video and the Mark time. `launch.json` records the program, its `PATH` and the names (never the values) of the variables the agent was given. Run folders are private working records, not shareable exports. They may hold pages the agent saved.

**The agent's environment.** Codex is started with only `HOME`, `USER`, `LOGNAME`, `LANG`, `TMPDIR`, `SHELL`, the `LC_*` variables and its own `PATH`, so an `OPENAI_API_KEY` or any other key in Chrome's environment never reaches it: cards run on your ChatGPT login, never on the API.

## Claude Code (not offered in this version)

Claude Code was built as a second card program and tested live once (Claude Code 2.1.310): its file tools stayed inside the card's job folder, but its page-reading tool (WebFetch) runs on your Mac and could connect to your Mac's own network addresses. A card cannot read its sources without that tool, so the panel does not offer Claude Code; a later version will read the pages for it. Nothing here asks you to test it. This version makes cards with Codex only: install records Claude Code when it finds it, and the doctor and the panel say that it is not offered. Its entry stays in `host/harnesses.json`, off.

## The helper's check of a card

After the agent, plain code checks the card: every quote must be in the passage sent, every source passage in the saved copy of its page, and every cited page is fetched again (public addresses only, within one budget: 180 s, 64 MiB, 20 pages). A source it could not check is shown as unconfirmed, with the reason.

**What the evidence allowance caps:** it is charged with the bytes fetched, the text extracted from each page before it is masked (HTML text as it is produced, PDF text as the helper writes it) and the bytes read from saved evidence files, up to 64 MiB per check; a file or read that would go past it is refused. It counts those bytes, not what the host writes: a masked copy can be longer than the text charged for it, and a transfer can read one more chunk, or a saved file that grows while it is read one more byte, before it is refused (those bytes are charged too). It does not cap the work of decoding HTML markup that yields no text (tags and comments are decoded, and only the text they produce is charged), nor PDFKit building a page whose character count fits what is left but whose UTF-8 bytes do not (that page is built, then refused); the reads of the card, `job.json` and `prefix.txt` are outside it.

**The start proposal and the caption clean-up are off.** Both commands stay in `host/harnesses.json` with an `off_reason`. Shown: in two live runs the proposal's event log held no tool call. Not shown: that Codex offers the proposal no tools; so you choose a passage's start yourself with Back and Forward.

## What each file does

- `extension/`: the Chrome extension (Manifest V3): `content.js` (the Mark button and the panel), `lib.js` (the panel's texts), `captions.js` (the caption recorder), `background.js` (the relay to the helper), `manifest.json`.
- `host/native_host.py`: the helper Chrome starts (native messaging). `host/bridge.py`: messages, jobs, the worker and the card's status. `host/build_job.py`, `host/click.py`, `host/captions.py`: the job and the heard words. `host/live_check.py`: the helper's own check of a card (quotes, saved pages, live pages). `host/codex_check.py`, `host/claude_check.py`: each program's health. `host/user_config.py`: the install record and settings. `host/install.py`: install, uninstall, remove-cards and the doctor. `host/harnesses.json`: the command line of each card program. `host/cleanup.py` and `host/propose.md`: the caption clean-up and the start proposal, both off in this version.
- `skill/armchair-tracer/`: the instructions, schema and self-check the agent gets with every job.
- `install.command`, `uninstall.command`: double-click versions of install and uninstall.
- `docs/`: this file, the sources and the diagram.

## Tests

```sh
python3 -m unittest discover -s host -p 'test_*.py'
```

39 tests run, offline and with no private data: fake Codex and fake Claude Code programs, scratch home folders, and a minimal page in Node for the extension's code (the extension tests need Node.js: `node` on the `PATH`, or `NODE=/path/to/node`). They do not cover a real Codex or Chrome, the network, Gatekeeper, the replays of recorded cards or the checks against prepared clips; those tests read private recordings and run records, so they are not published.
