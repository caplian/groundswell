# Contributing

Groundswell is a small project and I maintain it alone. The most useful thing you can send is a report of something
going wrong, and that needs no code.

## Reporting a problem
[Open an issue](https://github.com/caplian/groundswell/issues/new/choose) and pick the form that fits.

**A report said something wrong.** Tell me the question you asked, the model and the model server, the sentence, the
quote it cites (the report's page shows it beside the sentence) and what the source page really says. One sentence
per issue is easiest to follow.

**The program failed, or a step in a guide didn't work.** Tell me the command, the last lines it printed, what
`groundswell check` says, your system and the version (`pip show groundswell`).

**You ran it somewhere I haven't.** A whole investigation on Windows, a single 24 GB card, LM Studio's desktop app,
another model. Reports that it just worked are useful too.

Before you paste a report or a log, read it through. The pages a report quotes are public, but the question is yours.

Vulnerabilities go through a private report, not an issue. [SECURITY.md](SECURITY.md) says how.

## Proposing a change
Read [docs/TRIED.md](docs/TRIED.md) first. It lists the ideas that were tested and not kept, with what each test
gave, so nobody has to try them twice.

For anything bigger than a small fix, open an issue before you write the code. I'd rather talk it through than turn
down finished work.

If your change touches how the program reads pages or writes sentences, say what you measured: the question, the
model, and the result before and after. The [front page](README.md#how-right-it-is) and
[docs/SETUP.md](docs/SETUP.md) say how the published numbers were measured.

Keep a pull request to one change.

## Working on the code
From a clone ([docs/SETUP.md](docs/SETUP.md) has the long form):

```
git clone https://github.com/caplian/groundswell.git
cd groundswell
python3 -m venv .venv
.venv/bin/pip install -c constraints.txt -e '.[test]'
.venv/bin/python -m pytest -q
```

The tests need no network and no model, and the ones that use saved data skip when it isn't there. Every push and
pull request runs them on Linux (Python 3.12, 3.13 and 3.14) and on Windows (Python 3.12).

[docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md) names the file behind each step of an investigation.

## Licence
The program is under [PolyForm Noncommercial 1.0.0](LICENSE). The front page's [Licence](README.md#licence) section
says what that allows.
