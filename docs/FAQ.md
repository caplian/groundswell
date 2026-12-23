# FAQ

## Can I trust what a report says?
Not without checking. On cases the program had never seen, one to three sentences in forty had a serious error
([the numbers](../README.md#how-right-it-is)). Every sentence comes with the quote it rests on, so checking the ones
you care about is quick. Do it before you rely on them or pass them on.

## How long does an investigation take, and what does it cost?
15 to 40 minutes, mostly depending on the model. The searches cost 0.13 to 0.21 USD an investigation in the measured
runs. Exa's free plan gave 10 USD of credit a month when this was written (December 2026), which covers dozens of
investigations, and the program stops paying at 1 USD an investigation and 5 USD a calendar month. The model runs on
your own card, so that part costs you electricity.

## Will it run on my card?
With 12 GB or more, yes: the guides say which model to take. With 8 GB it works but runs about five times slower, so
an investigation would take hours. I haven't run a whole one that way.

## Does it work on Windows? On a Mac?
On Windows it starts without WSL and its tests pass, but no whole investigation has been run there yet. If you try,
please [tell me how it went](https://github.com/caplian/groundswell/issues/new/choose). It hasn't been tried on macOS.

## Can I use Ollama or LM Studio?
Ollama, yes. LM Studio, not with version 0.1.2: the check passes and then the run gathers nothing. That's fixed in
the next version.
Other servers of the same kind get a test request before a run, but I haven't measured a run with them.
[MODELS.md](MODELS.md) has the details.

## Can I use a hosted model instead of my own card?
Not in this version.

## Why do I need a search key? Can't it use SearXNG?
It can send searches to your own SearXNG instance, to Exa, or to both. All the measured runs used Exa, and I haven't
measured a run with SearXNG alone, so I can't tell you how good the reports are that way.

## Can I ask in a language other than English?
You can try. Only questions in English were measured.

## What does it send out of my machine?
The searches, the page requests, and the names of the companies and people in a case, which are looked up in two
public registers. No telemetry. [PRIVACY.md](PRIVACY.md) lists every one.

## Can I use it at work?
Not for commercial work. The licence allows personal use, study, research, and use by charities, schools, public
research bodies and government. See [Licence](../README.md#licence).

## I have an idea to make the reports better.
Check [TRIED.md](TRIED.md) first to see whether it's already been tested, then
[open an issue](https://github.com/caplian/groundswell/issues/new/choose).
