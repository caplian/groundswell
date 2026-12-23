<p align="center">
<picture>
<source media="(prefers-color-scheme: dark)" srcset="docs/logo-dark.png">
<img src="docs/logo-light.png" alt="" width="128">
</picture>
</p>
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
<a href="docs/FAQ.md"><b>FAQ</b></a> ·
<a href="CHANGELOG.md"><b>Changelog</b></a>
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

Groundswell investigates a question such as *what happened at Wirecard, and where are its executives now?* A language
model on your own graphics card searches the web, reads dozens of pages and writes a report. That takes 15 to 40
minutes.

Each sentence of the report ends with a citation. On the report's page you point at it to see the exact words it
came from, with a link to the page they're on. A claim with no quote on its page is dropped.

> [!WARNING]
> **These reports are written by a program, and they can be wrong.** On cases it had never seen, between one and three
> sentences in forty had a serious error ([the numbers](#how-right-it-is)). Every sentence comes with its quote for
> that reason. Read the ones that matter against their source before you rely on them or share them.

## Why you might want it
Every sentence cites the words it rests on, and the report ends with the full list of quotes and where each one came
from.

The model runs on your own card, through llama.cpp, Ollama or LM Studio. There's no telemetry. What does go out is
the searches, the page requests and a few look-ups of names in public registers, and
[PRIVACY.md](docs/PRIVACY.md) lists every one.

The error rates are published, further down this page, along with the [known limits](docs/LIMITS.md) and the
[ideas that were tried and didn't work](docs/TRIED.md).

## Why you might not
- It makes mistakes about real people and companies: a wrong day, a hedge that got lost, an accusation stated too
  firmly. You have to read the quotes.
- You need a graphics card with 12 GB or more, and the model that fits in 12 GB writes dates worse than the one the
  numbers below were measured with.
- You need a search key from Exa. An investigation used 0.13 to 0.21 USD of searches in the measured runs, and Exa's
  free plan gave 10 USD of credit a month when this was written (December 2026), so you may never pay anything.
  Either way the program stops at 1 USD per investigation.
- It's young, and I've only run it on my own machine. On Windows it starts and its tests pass, but no whole
  investigation has been run there yet. It hasn't been tried on macOS, and there's no Docker image or PyPI package.
- Only questions in English have been measured.
- The [licence](#licence) doesn't allow commercial use.

## Quick start
| What you need | |
|---|---|
| A machine | Linux, or Windows (untested, see [its guide](docs/WINDOWS.md)) |
| A graphics card | 12 GB or more; 24 GB for the model the program was developed with ([which model for which card](docs/MODELS.md)) |
| A model server | [llama.cpp](https://github.com/ggml-org/llama.cpp), [Ollama](https://ollama.com/download) or [LM Studio](https://lmstudio.ai), with the model loaded |
| Python | 3.12 or later |
| A search key | [Exa](https://exa.ai). Its free monthly credit covers dozens of investigations |

If you're starting from nothing, there are two short guides that go from an empty machine to a first report, one
for **[Linux](docs/LINUX.md)** and one for **[Windows](docs/WINDOWS.md)**. They tell you which model to download for
your card and what that choice costs you.

If you already have a model server running:

```
pipx install git+https://github.com/caplian/groundswell
groundswell check --model http://127.0.0.1:8080 --model-name MODEL --exa-key-file ~/.config/exa-key
groundswell ui
```

`MODEL` is whatever name the model has in your server. `check` tests the server and the search, tells you in a line
what to fix if something's off, and saves your settings. `ui` prints the address of a page on your own machine. Open
it, type your question, and come back in 15 to 40 minutes.

![The page: the box for a question and the list of investigations](docs/page.png)

From the terminal:

```
groundswell report "Investigate the collapse of Wirecard and what happened to its executives" --out runs/wirecard
```

The report lands in `runs/wirecard/report.md`, with the same thing as a web page in `report.html`.

`uv tool install git+https://github.com/caplian/groundswell` works too. If you'd rather clone the repository, to read
the code, run the tests or install the exact package versions of the measured runs, [docs/SETUP.md](docs/SETUP.md)
shows how. Expect rough edges, and please [tell me about them](https://github.com/caplian/groundswell/issues).

## What a report looks like
[examples/danske-bank.md](examples/danske-bank.md) is a whole report, exactly as the program wrote it.
`examples/danske-bank.html` is the same report as a page, the one in the picture at the top. Open it in a browser
after cloning: pointing at a citation (or tapping it) shows its quote, and a click takes you to the quote in the list
at the end, which links to the place on the source page.

Here's one of its sentences:

> Danske Bank acknowledged that reprehensible conditions at the Estonian branch and Group level allowed the branch to
> be misused for suspicious transactions from 2007 to 2015. (danskebank.com) [C81]

and, at the end of the report, the fact it cites, with the words copied from the page:

> - **C81** “The investigations showed that from 2007 and 2015 reprehensible conditions at our Estonian branch and at
>   Group level allowed Danske Bank’s branch in Estonia to be misused for suspicious transactions,”
>   <https://danskebank.com/investigations>

A report has an opening, sections, a timeline, a list of what isn't known, the sources and the quotes.

That example also went through an outside check of every one of its sentences:
79 right, 8 loosely worded and 1 serious error in 88. The whole check is in
[examples/danske-bank-checked.md](examples/danske-bank-checked.md).

## How right it is
Each report in this table went through an outside check of 40 of its sentences, each one read against the quotes it
cites. A "serious" error is a sentence that says something its quotes don't support about a person, a sum, a date or
the outcome of a case.

| Model | Case | Right of 40 | Serious errors | Time |
|---|---|---|---|---|
| the model it was developed with | two cases it was developed on | 37 and 39 | 0 and 0 | about 37 min |
| the same | a Spanish corruption trial, never seen | 38 | 1 | 35 min |
| the same | a retracted scientific paper, never seen | 31 | 3 | 30 min |
| **Qwen3.8 27B, Q4_K_M** (the one in the guide) | a German criminal trial of former car-company managers, never seen | 32 | 2 | 38 min |

A sample of 40 doesn't see everything: the check of all 88 sentences of one of the two developed-on reports (the
example above) found one serious error that its sample of 40 hadn't included.

Blind readers preferred each of the two never-seen reports to the report an earlier version of the writer made from
the same pages (four readings of four).

The first three rows come from a community fine-tune that this page doesn't link to, because its file states no
licence and no origin. The last row is the model the guides give you. The smaller model for 12 GB cards isn't in the
table: compared on the same material it reads pages as well and writes dates worse, and its one whole report wasn't
checked sentence by sentence. All of it was measured on one machine with two 12 GB cards; a single 24 GB card is
untested. [docs/MODELS.md](docs/MODELS.md) has the details.

## Before you share a report
The program writes about real people and companies from public pages, and it gets things wrong. What you do with a
report is on you. Before you share one, read every sentence that matters against its quote, and open the page. An
accusation is reported with who makes it, but it's still an accusation. The program never publishes anything by
itself.

## Documentation
- [Linux guide](docs/LINUX.md) and [Windows guide](docs/WINDOWS.md): from an empty machine to a first report
- [Set-up, the long form](docs/SETUP.md): every option, and how each thing was measured
- [Models and servers](docs/MODELS.md): the model behind the numbers, the smaller one for 12 GB cards, and which
  servers work
- [Known limits](docs/LIMITS.md) and [what was tried and not kept](docs/TRIED.md)
- [What leaves your machine](docs/PRIVACY.md)
- [How it works](docs/HOW-IT-WORKS.md), with the file behind each step
- [FAQ](docs/FAQ.md) and [changelog](CHANGELOG.md)

## Contributing
The most useful thing you can send me is a report of something going wrong: a sentence a report got wrong, a step
in a guide that didn't work, a run on a machine I've never tried.
[Open an issue](https://github.com/caplian/groundswell/issues/new/choose) and pick the form that fits.
[CONTRIBUTING.md](CONTRIBUTING.md) says what to put in it, how to propose a change and how to run the tests. If you
have an idea for improving the reports, look at [docs/TRIED.md](docs/TRIED.md) first, because there's a fair chance
it's already been tried.

Vulnerabilities are reported privately. [SECURITY.md](SECURITY.md) says how, and what the program exposes.

## Licence
[PolyForm Noncommercial 1.0.0](https://polyformproject.org/licenses/noncommercial/1.0.0) (see `LICENSE` and `NOTICE`).
You may use, change and share the program for any noncommercial purpose: personal use, study, research, and use by
charities, schools, public research bodies and government. **Commercial use is not permitted.** The source is public
so that it can be read and checked, but under this licence it isn't "open source" in the sense of the Open Source
Initiative.

The program ships no data. The screening lists that `investigate` can use are imported by the user
(`scripts/import_lists.py`) under their own licence, and the quotes in the example belong to their publishers.
