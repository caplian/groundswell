<p align="center"><img src="docs/logo.png" alt="" width="104"></p>
<h1 align="center">groundswell</h1>
<p align="center">
Ask a question. A language model on your own machine reads the web and writes a report<br>
in which every sentence shows the quoted words it rests on.
</p>
<p align="center">
<a href="docs/LINUX.md"><b>Linux guide</b></a> ·
<a href="docs/WINDOWS.md"><b>Windows guide</b></a> ·
<a href="examples/danske-bank.md"><b>An example report</b></a> ·
<a href="#how-right-it-is"><b>How right it is</b></a> ·
<a href="docs/TRIED.md"><b>What was tried</b></a>
</p>
<p align="center">
<a href="https://github.com/caplian/groundswell/actions/workflows/tests.yml"><img src="https://github.com/caplian/groundswell/actions/workflows/tests.yml/badge.svg" alt="tests"></a>
<a href="https://github.com/caplian/groundswell/releases"><img src="https://img.shields.io/github/v/release/caplian/groundswell?color=111111&label=release" alt="release"></a>
<img src="https://img.shields.io/badge/python-3.12%2B-111111" alt="Python 3.12 or later">
<img src="https://img.shields.io/badge/Linux%20%C2%B7%20Windows-111111" alt="Linux and Windows">
<a href="#licence"><img src="https://img.shields.io/badge/licence-PolyForm%20Noncommercial-111111" alt="licence: PolyForm Noncommercial 1.0.0"></a>
</p>

![A report as a page: the pointer on a citation shows the quoted words it rests on](docs/report.png)
<p align="center"><i>A report as a page. Each citation shows the words it rests on.</i></p>

**A program writes these reports and they can be wrong.** On cases it had never seen, between one and three sentences
in forty had a serious error ([the numbers](#how-right-it-is)). Each report ends with the quote and the address behind
every fact, and its page shows the quote beside the sentence, so that a sentence can be read against its source
before it is relied on.

## Quick start
**Who can run this today:** someone with a Linux machine (or a Windows one: untested, see its guide) and a graphics
card of 12 GB or more (24 GB for the model it was developed with), who can install llama.cpp or Ollama, and who will
pay a search service 0.13 to 0.21 USD an investigation. It has been run on one machine only, by its author: expect
rough edges, and please report them.

Two short guides go from nothing to a first report: **[Linux](docs/LINUX.md)** and **[Windows](docs/WINDOWS.md)**
(on Windows it starts without WSL and its tests pass, but no investigation was run there: untested). Each says which
model to take for your card and what that choice costs. [docs/SETUP.md](docs/SETUP.md) is the long form: every
option, and how each thing was measured.

You need Python 3.12 or later, a model server (llama.cpp or Ollama) with the model loaded, and a search key.

```
pipx install git+https://github.com/caplian/groundswell
groundswell check --model http://127.0.0.1:8080 --model-name MODEL --exa-key-file ~/.config/exa-key
groundswell ui
```
`uv tool install git+https://github.com/caplian/groundswell` installs it the same way. To read the code, run the tests
or install the exact package versions of the measured runs, clone it instead: the guide says how.

`MODEL` is the name you gave the model in your model server (each guide says which). `check` tests the model server
and the search, says in one line each what to fix, and saves the settings. `ui` prints
the address of a page on your own machine: open it, write the question, wait a quarter of an hour to forty minutes (the model decides), read the report.

![The page: the box for a question and the list of investigations](docs/page.png)

The same in the terminal:
```
groundswell report "Investigate the collapse of Wirecard and what happened to its executives" --out runs/wirecard
```
`runs/wirecard/report.md` is the report and `report.html` the same as a page.

## What a report looks like
[examples/danske-bank.md](examples/danske-bank.md) is one, whole, as the program wrote it
(`examples/danske-bank.html` is the same as a page, the one in the picture above: open it in a browser after cloning;
the pointer on a citation, or a tap, shows its quote; a click goes to the quote in the list at the end, which
links to the place on the source page);
[examples/danske-bank-checked.md](examples/danske-bank-checked.md) is what
an outside check of every one of its sentences found: 79 right, 8 loosely worded and 1 serious error in 88. One of
its sentences:

> Danske Bank acknowledged that reprehensible conditions at the Estonian branch and Group level allowed the branch to
> be misused for suspicious transactions from 2007 to 2015. (danskebank.com) [C81]

and at the report's end the fact it cites, with the words copied from the page:

> - **C81** “The investigations showed that from 2007 and 2015 reprehensible conditions at our Estonian branch and at
>   Group level allowed Danske Bank’s branch in Estonia to be misused for suspicious transactions,”
>   <https://danskebank.com/investigations>

A report has an opening, sections, a timeline, what is not known, the list of sources and the quotes.

## How right it is
Measured by an outside check of 40 sentences a report, each read against the quotes it cites. "Serious" is a sentence
that says something its quotes do not support about a person, a sum, a date or the outcome of a case.

| Model | Case | Right of 40 | Serious errors | Time |
|---|---|---|---|---|
| the model it was developed with (below) | two cases it was developed on | 37 and 39 | 0 and 0 | about 37 min |
| the same | a Spanish corruption trial, never seen | 38 | 1 | 35 min |
| the same | a retracted scientific paper, never seen | 31 | 3 | 30 min |
| **Qwen3.8 27B, Q4_K_M** (the one in the guide) | a German criminal trial of former car-company managers, never seen | 32 | 2 | 38 min |

A sample of 40 does not see everything: the check of all 88 sentences of one of the two developed-on reports (the
example above) found one serious error that its sample of 40 had not included.

Blind readers preferred each of the two never-seen reports to the report an earlier version of the writer made from
the same pages (four readings of four).

**About the models.** The program was developed and measured with one model: a community fine-tune of Qwen3.8 27B
with its refusals removed, at Q4_K_M. Its file states no licence and no origin, so this page does not point to it.
The guide names the base model it was made from, **Qwen3.8 27B** (Apache-2.0): given the same saved pages, it
extracted 92 claims where the first model extracted 94, cited the same lines of the page for 94 in 100 of them, and
refused nothing; its end-to-end result is the last line of the table (run from a fresh install by the guide's own
commands, asked through the page). All of it was measured on one machine: Linux,
two cards with 24 GB of memory between them. A single card with 24 GB is untested.

**A smaller model, for a 12 GB card.** Gemma 4 12B (Apache-2.0), compared with the model above on the same
material: it reads pages as well (of the same 25 saved pages the program kept 92 of its claims and 98 of the other's;
an outside reader, not told which was which, found 24 of 30 right and 22 of 30) and several times faster; it writes
dates worse (from the same gathered facts, 35 of 40 sentences right and 2 serious errors, both the day of a page given
as the day of the event, where the other had 37 and none). One whole investigation with it, through Ollama, took 14.6 minutes where the other took 29.8; that report was not checked sentence by sentence. The two guides give the files and the commands.

**Other servers.** llama.cpp's `llama-server` is the measured one. Ollama works (measured: version 0.40.19, with the
model above): the program asks it what context the model is loaded with and refuses under 20,000 tokens, because
Ollama cuts a longer request without saying so. LM Studio and other servers with the same kind of address are tried
with one long request before a run: untested. What the program needs from any of them: replies in a JSON schema
through `response_format`, room for 20,000 tokens in one request, and a model that can be run with its thinking off.

## What leaves your machine
- **No telemetry.** The program reports nothing to its authors or to anyone else.
- **The searches.** Each search question goes to Exa (a paid service, with your key), to your SearXNG instance, or to
  both. Exa cost 0.13 to 0.21 USD an investigation in the measured runs; the program stops paying at 1 USD an investigation and
  5 USD a calendar month.
- **The page requests.** Pages are fetched from their sites from your own address, with a browser's identification,
  and the program does not read `robots.txt`. A person asking a few dozen pages for one question is what this was
  made for; do not point it at a site in bulk.
- **Public registers.** The names of the companies and people a case is about are looked up in the GLEIF register of
  legal entities and in the US Federal Register, with the program's own identification (`Groundswell/0.1`).
- **Copies.** A page its site refuses is read in the copy Exa already has, and the report marks it as a copy.
  `--no-copies` leaves such a page unread. The program never retries a refused page under another disguise.
- **Company filings.** Only with `SEC_CONTACT` set in the environment (the contact address the SEC asks of automated
  clients) are filings read from SEC EDGAR; that address is sent with the requests to the SEC's hosts and with no
  other request.
- **Everything else stays**: the model, the pages read, the claims, every reply, the report. A run's folder holds no
  key and no network address of yours.

## Responsible use
The program writes about real people and companies from public pages, and it makes mistakes: a wrong day, a hedge
lost, an accusation told too firmly. Whoever uses it answers for what they do with a report. Before sharing one, read
each sentence that matters against its quotes, and open the page. An accusation is given with who makes it; it is
still an accusation. The program publishes nothing by itself.

## Known limits
- **Serious errors on new cases:** one, three and two sentences in forty on the three never-seen cases above. The two
  of the last one: an arrest warrant told without its being overturned two weeks later, and a three-year probation
  period told as a three-year sentence.
- **The opening can join two publishers** and give one what the other said (a newspaper's estimate told as the court's
  finding). Seen in two of five openings.
- **A day told as the day it happened** when it is the day of the page, or of a note on it: 5 of 183 sentences in two
  measured reports.
- **Every publisher weighs the same:** a textbook chapter or a partisan site is cited like a court or a newspaper. The
  publisher's kind is rough: a party's own site, and a regulator outside .gov, are counted as news outlets.
- **A hedge can be lost** when a fact is stored ("would have earned" kept as "earned").
- **Sources that contradict each other are not flagged.**
- **A question a politician asks can be told as an accusation.**
- **A page can carry a date earlier than an event it tells** (the date of its first version).
- **The day rule knows English and Portuguese words of saying.** It errs to the safe side: the day of an act told
  through such a word can be printed as "reported", or left out.
- **Questions in English only** were measured.

Not in this version: a measured run with LM Studio; model services paid by the request; Docker and a PyPI package; a measured
run on Windows, and macOS; a measured run with SearXNG as the only search; the program's own identification and `robots.txt` in requests
for web pages (it changes which pages answer, so it needs measuring first).

## How it works
1. **Plan** (`plan.py`): the question becomes a premise, parties and a list of sub-questions.
2. **Gather** (`gatherer.py`, `search.py`, `fetch.py`, `records.py`): each sub-question is searched, pages and official
   records are read, and the model extracts claims. A claim is kept only with a quote found on its page (`claims.py`,
   `claim_rules.py`).
3. **Write as one story** (`story.py`, `story_fields.py`, `story_context.py`): the writer chooses the facts, plans
   sections, writes one sentence to one event with its source, has the model check every sentence against the quotes
   it cites, and adds an opening, a timeline and what is not known. Days, figures, order and who published are settled
   by code before the model writes. The day of an act is given only when the fact's own quote writes it so; the day
   something was said, announced or published is printed in the timeline as "reported".
4. **Show the quotes** (`quotes.py`): the quote and the address of every cited fact are added to the report, and the
   report is written again as one page.

`report` runs 1 to 4; `write` runs 3 and 4 over a saved gathering; `check` (`preflight.py`, `settings.py`) tests the
set-up; `ui` (`ui.py`) is the local page. `investigate` runs the gathering and then an older, longer writer with its
own analysis (`analysis.py`, `section_writer.py`, `proceedings.py`, `cross.py`, `render.py`). `pipeline.py` runs the
stages and saves each one; `__main__.py` is the command line (`groundswell report --help`).

Ideas that were tested and not kept, with what each test gave, are in [docs/TRIED.md](docs/TRIED.md): read it before
proposing a change.

## Tests
From a clone (see the guide): `.venv/bin/pip install -c constraints.txt -e '.[test]'`, then `.venv/bin/python -m pytest -q`: no network and no model
are needed. Tests that use saved data skip when it is absent.

## Security
[SECURITY.md](SECURITY.md) says how to report a problem and what the program exposes.

## Licence
[PolyForm Noncommercial 1.0.0](https://polyformproject.org/licenses/noncommercial/1.0.0) (see `LICENSE` and `NOTICE`).
You may use, change and share the program for any noncommercial purpose: personal use, study, research, and use by
charities, schools, public research bodies and government. **Commercial use is not permitted.** The source is public
to be read and checked; under this licence it is not "open source" in the sense of the Open Source Initiative.

The program ships no data: the screening lists that `investigate` can use are
imported by the user (`scripts/import_lists.py`) under their own licence. The quotes in the example belong to their
publishers.
