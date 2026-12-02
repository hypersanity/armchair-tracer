# Known sources of small inaccuracies

Read this before you write a card. None of these is fatal on its own, but each can make a card
slightly wrong without anyone noticing. If one applies to your mark, name it by its id in the
card's `limits` (e.g. "T1: the claim sits in a 4-second turn right after a seam, so the speaker
label may be wrong"). Also read `clip-notes.md` in the job folder if there is one: it lists what is
known about this particular clip (extra voices, teasers, played clips).

## T: the transcript
- **T1 Voice-label slips.** The speech-to-text model sometimes puts a voice under the other
  speaker's label, even inside one request (seen by ear on a test clip at four places). Speaker labels
  are probable, not proven. Be most careful with short turns, interruptions and back-and-forth.
- **T2 Extra voices.** Cold-open teasers, played clips (news, interviews, a match commentary), ads, a
  separately recorded subscribe plea, off-mic laughter. They may get their own label or be filed
  under the host or guest. The clip notes list the known ones.
- **T3 Chunk seams.** Audio is transcribed in 300 s pieces that overlap by 15 s; labels are matched
  across each seam (marked ⟂). A match can be wrong, so a label change right at a seam is weaker
  evidence than one mid-chunk.
- **T4 Mishearing.** Names, numbers, units and negations ("can"/"can't") are the usual errors.
  (Seen: "naive" transcribed where the speaker said "whiny".)
  If a claim hinges on one of them, quote the exact words and say the claim depends on them.
- **T5 Crosstalk.** When two people talk at once, one label may hold both voices' words.
- **T6 Times are approximate** (about ±1 s); never build an argument on exact timing.

## S: reading what was said
- **S1 Said vs stood behind.** Reading a headline, quoting someone or retelling a view is reporting
  it, not asserting it. Own the claim to the source and record the speaker's stance.
- **S2 Irony, jokes, sarcasm, hyperbole** ("lovely weather for a picnic", said in a hailstorm). Record
  the stance; do not test the literal words as a sincere claim.
- **S3 Hedged speculation** ("my hunch, and it is only a hunch, is that the ferry fares went up"). Keep
  the hedge in the claim; do not test it as a firm assertion.
- **S4 Half-remembered attributions** ("I think a Victorian engineer said that, or was it a novelist?").
  Check what the speaker meant and what the real source says; do not mark the speaker as wrong for
  flagging his own uncertainty.
- **S5 Personal experience and opinion** are not testable claims; say so instead of forcing a verdict.
- **S6 As heard.** You see nothing after the marked words. The speaker may correct or qualify the
  point later; the card judges only what was heard up to the mark.

## R: the research
- **R1 Unreachable pages.** Some publishers block automated access. A passage that cannot be confirmed
  live is "unconfirmed", not false.
- **R2 PDF text layers** drop spaces or carry stray characters. Quote the passage as it reads to a
  person and note the quirk.
- **R3 Excerpt-only fetch tools.** Some harnesses return a summary or excerpts instead of the page. Say
  in `limits` when your evidence files are excerpts.
- **R4 Evidence after the conversation.** Judge the claim as of when it was spoken; give the date of
  any later evidence and say whether it changes the picture.
- **R5 Imprecise citations.** The URL must be where the quoted passage is (not an abstract page for a
  passage from the full text).
- **R6 Verdict variability.** Separate runs can give different verdicts on the same borderline claim
  (seen: "conflicting" vs "refuted"). Always state which exact claim you judged and why that verdict
  and not the neighbouring one.
