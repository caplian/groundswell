# Known limits

These are the faults I know about, with how often each one was seen where it was counted. If you find one that isn't
here, please [open an issue](https://github.com/caplian/groundswell/issues/new/choose).

- **Serious errors on new cases:** one, three and two sentences in forty on the three never-seen cases in the
  [table](../README.md#how-right-it-is). The two in the last one were an arrest warrant reported without saying it
  was overturned two weeks later, and a three-year probation period reported as a three-year sentence.
- **The opening can join two publishers** and give one what the other said (a newspaper's estimate told as the
  court's finding). Seen in two of five openings.
- **The day of the page gets told as the day it happened**, or the day of a note on the page does: 5 of 183
  sentences in two measured reports.
- **Every publisher weighs the same.** A textbook chapter or a partisan site is cited like a court or a newspaper.
  The publisher's kind is rough too: a party's own site, and a regulator outside .gov, are counted as news outlets.
- **A hedge can be lost** when a fact is stored ("would have earned" kept as "earned").
- **Sources that contradict each other aren't flagged.**
- **A question a politician asks can be told as an accusation.**
- **A page can carry a date earlier than an event it tells**, because it's the date of the page's first version.
- **The rule for dates only recognises "said", "announced" and similar verbs in English and Portuguese.** It errs
  on the safe side: when an act is told through one of those verbs, its day can come out as "reported", or be left
  out.
- **Only questions in English were measured.**
- **LM Studio doesn't work with version 0.1.2.** The check passes and then the run gathers nothing. Fixed in the
  next version.

## Not tested yet
- A whole investigation on Windows
- macOS
- SearXNG as the only search

## Not in this version
- Hosted models paid by the request
- A Docker image and a PyPI package
- The program's own identification and `robots.txt` in requests for web pages. That changes which pages answer, so
  it needs measuring first.
