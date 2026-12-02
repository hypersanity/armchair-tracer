# Armchair Tracer

## What it is

- A fact-checking extension for YouTube, that works inside your Chrome browser.
- While you watch a video with captions on, you mark a passage.
- your own Codex checks the claims in it (at most three claims near the mark) and shows a card with sources. 
- It reads the captions on screen, not the audio. Mac and Google Chrome only, loaded unpacked (Developer mode).

## Use cases

This tool is about identifying and disposing the garbage as quickly as possible. Some examples:
- a science guru who is trying to explain the effects of [insert  miracle cure] on your health, but they also sell it as a health product. 
- a business guru who is trying to explain market behavior based on vague information, without a source in sight.
- a pseudoscientific influencer who is trying to advocate for ideological views, for clout.

These are obvious examples. But there are also less obvious examples, where highly praised public figures with deep expertise in one domain, either make mistakes or deliberately misinform the viewer to save face because they overreach in another. Another useful example is when one person accuses another about having the facts wrong, which we often see during heated political debates.

The tool is meant to sample moments that trigger your personal bullshit detector, but the verdicts shouldn't be taken for granted.

## Positioning Notes

With regard to factchecking on social media, I wish to present several assumptions of mine, which may even be in conflict with the usefulness of the tool.
1. As individuals, we can neither be experts, nor knowledgeable in every known domain.
2. With the rapid developments of social media services designed to capture retention, it seems that information-is-power-mindset has never been more salient.
3. Since Social Media feeds us with a wide range of signals and even more noise, outsourcing intelligence and deciding on a signals' quality through sentimental consensus, may be a failing strategy despite its historic evolutionary significance.
4. The  aforementioned is not only fueled by survival instincts, but also fueled by our greed for power. This is a high-risk-high-reward tradeoff because over-reliance on what others have to say makes us gullible (I acknowledge that the same goes for trusting the output of LLM, but it requires more nuance, since 1) the user decides how to interact with it, 2) LLM models hallucinate less with every generation even if the risk is never zero, but I find that trivial for low stakes information seeking).
5. Some of us may just be looking for belongingness online, which could increase the danger because it could mean surrendering to the opinions of others.

## Why it doesn't check whole videos

YouTube's Terms of Service (as shown on 30 November 2026) don't allow accessing the service "using any automated means (such as robots, botnets or scrapers)" without permission. Under the GDPR, the EU's data protection authorities warn that scraping personal data in bulk can significantly affect the people in it and needs a legal basis and safeguards (European Data Protection Board, Opinion 28/2024). So Armchair Tracer reads only the captions your own player shows, for the passage you mark, and never downloads transcripts or videos. A short marked passage also keeps the speaker and the context clear. Not legal advice.

## Demo

<!-- TODO before publishing: add the demo, a Creative Commons-licensed video (its licence checked before it goes in). -->

_Note_. the Demo shows version 0.8 working within the Chrome Browser.

## Install

1. Install Codex and log it in with your ChatGPT account: `codex login` in Terminal.
2. Clone or download this repository. Keep the folder outside Desktop, Documents and Downloads.
3. In Chrome, open `chrome://extensions`, switch on **Developer mode**, press **Load unpacked** and choose the folder's `extension` folder.
4. Double-click `install.command` in the folder, or run `python3 host/install.py install` in Terminal from the folder. If macOS says `python3` needs the command line developer tools, install them (`xcode-select --install`), then run it again. The last line says Done or Not done; each line above it names the next step.
5. Reload every YouTube tab that was open. Open a video, turn on captions (CC), play a little, press **Mark**, check the preview, then press **Send**.

Troubleshooting, the doctor and uninstalling: [docs/details.md](docs/details.md).

## How it works

![How Armchair Tracer works](docs/architecture.svg)

The extension sends the passage you mark to a small helper on your Mac, which runs your own Codex and checks its card before you see it.

## What leaves your Mac

Send gives Codex the selected words and the captions heard before them (at most 6,000 words), the video's ID and the job instructions. Nothing is sent before Send, and no audio, video file or account data is ever sent. Codex searches the web for sources, and afterwards the helper fetches the cited pages again to check the quotes. Cards run on your own ChatGPT plan, under OpenAI's terms.

## FAQ

**Can it make up evidence?** A verdict needs a passage copied word for word from a page the agent read; otherwise the claim is "not enough evidence". Afterwards plain code (no model) fetches every cited page again and counts the quotes it could not find. It can still misread a passage (since it may rely on YouTubes autogenerated subtitles), pick a weak source or get the speaker wrong. Furthermore, while this fact-checker is methodologically conservative, further testing is required (e.g., no serious comparisons against a basic LLM request – without quality checks – have been made as of yet).

**Do I need a subscription?** A ChatGPT account with Codex is enough. OpenAI's help centre says Codex is "included across ChatGPT plans", with usage limits by plan, so it should run on a free plan (still needs to be tested on a free plan); see OpenAI's [pricing page](https://chatgpt.com/pricing) for the current limits. Other harnesses, like Claude Code, Gemini CLI, DeepSeek, Ollama, Hermes etc. are currently not offered in this version, but are planned to be included.

## Credits

While I am sure that there are many similar tools out there, the closest public open-source project was made by Alan Daitch's [Live Fact Checker](https://github.com/alandaitch/live-fact-checker) prior to this project. However, my approach differs in that it conveniently works with your ChatGPT subscription, instead of the pay-as-you-go with API calls model. Furthermore, the evidence verdicts (i.e., the quality of the analysis) were inspired by AVeriTeC; QT30, Setty and Becker's podcast annotation work and Claimify shaped how a card separates what was said, who stood behind it and what can be checked. Built with Hermes Agent and Claude Opus 5.5; reviewed by Claude Fable 5.2 and GPT Astra 6.2. Cards run on the viewer's own Codex. Full references: [docs/sources.md](docs/sources.md).

## Not affiliated

Not affiliated with or endorsed by YouTube, Google, OpenAI or Anthropic; their trademarks belong to their owners.

## License
Copyright © 2026 Philip Ruehling (philip@hypersane.net)

MIT, see [LICENSE](LICENSE).
