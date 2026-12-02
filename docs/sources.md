# Sources

Works that shaped the design of Armchair Tracer as shipped. Each is credited for ideas; no code from any of them is in
this repository. Links were checked on 30 November 2026.

## Research

| Work | Authors | Year | Where | What it shaped |
|---|---|---|---|---|
| AVeriTeC: A Dataset for Real-world Claim Verification with Evidence from the Web | Michael Schlichtkrull, Zhijiang Guo, Andreas Vlachos | 2023 | [NeurIPS 2023, Datasets and Benchmarks](https://proceedings.neurips.cc/paper_files/paper/2023/hash/cd86a30526cd1aff61d6f89f107634e4-Abstract-Datasets_and_Benchmarks.html) | The four evidence verdicts; too little evidence is never a refutation. |
| QT30: A Corpus of Argument and Conflict in Broadcast Debate | Annette Hautli-Janisz, Zlata Kikteva, Wassiliki Siskou, Kamila Górska, Ray Becker, Chris Reed | 2022 | [LREC 2022, ACL Anthology 2022.lrec-1.352](https://aclanthology.org/2022.lrec-1.352/) | Keeping what a speaker said apart from what the speaker stood behind. |
| Annotation Tool and Dataset for Fact-Checking Podcasts | Vinay Setty, Adam James Becker | 2025 | [arXiv:2502.01402](https://arxiv.org/abs/2502.01402v1) | Marking claims during playback. |
| Towards Effective Extraction and Evaluation of Factual Claims (Claimify) | Dasha Metropolitansky, Jonathan Larson | 2025 | [arXiv:2502.10855](https://arxiv.org/abs/2502.10855v2) | Stating a checkable claim without adding to what was said. |
| Molecular Facts: Desiderata for Decontextualization in LLM Fact Verification | Anisha Gunjal, Greg Durrett | 2024 | [arXiv:2406.20079](https://arxiv.org/abs/2406.20079v1) | Keeping the original words, the claim and the added context separate. |
| Overview of DialAM-2024: Argument Mining in Natural Language Dialogues | Ramon Ruiz-Dolz, John Lawrence, Ella Schad, Chris Reed | 2024 | [ACL Anthology 2024.argmining-1.8](https://aclanthology.org/2024.argmining-1.8/) | Checking who asserted a reported claim. |

## Tools and projects studied

| Work | Maintainer | Where | What it shaped |
|---|---|---|---|
| Live Fact Checker | Alan Daitch | [github.com/alandaitch/live-fact-checker](https://github.com/alandaitch/live-fact-checker) | A plain Manifest V3 extension reading visible captions; also what not to adapt (the channel as the speaker, a confidence colour, a link as evidence). Studied, not copied. |
| CheckMate | JournalismAI | [journalismai.info](https://www.journalismai.info/blog/ai-for-factchecking-video-claims) | A highlighted passage with playback and an editable attribution. |

## Platform documentation

| Page | Maintainer | Where | What it shaped |
|---|---|---|---|
| Native messaging | Google Chrome | [developer.chrome.com](https://developer.chrome.com/docs/extensions/develop/concepts/native-messaging) | The boundary between the extension and the helper on your Mac. |
| Manifest: key | Google Chrome | [developer.chrome.com](https://developer.chrome.com/docs/extensions/reference/manifest/key) | One extension ID on every Mac. |
| Content scripts | Google Chrome | [developer.chrome.com](https://developer.chrome.com/docs/extensions/develop/concepts/content-scripts) | Reading the captions the page shows, from an isolated script. |
| Agent Skills | Agent Skills | [agentskills.io](https://agentskills.io) | The instructions, schema and self-check travel with every job. |
| Codex: Non-interactive mode | OpenAI | [developers.openai.com](https://developers.openai.com/codex/noninteractive) | Running your own Codex without a chat window. |
| Codex CLI | OpenAI | [learn.chatgpt.com](https://learn.chatgpt.com/docs/codex/cli) | Accepting a Codex with or without Node. |
| Terms of Service | YouTube | [youtube.com](https://www.youtube.com/t/terms?hl=en&gl=US) | Reading only the captions your own player shows, never downloading. |
