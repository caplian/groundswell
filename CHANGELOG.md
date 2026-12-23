# Changelog

What changed in each version. The [releases page](https://github.com/caplian/groundswell/releases) has the full notes,
with what was measured for each one.

## 0.1.3 (23 December 2026)
- LM Studio works. In 0.1.2 an investigation took LM Studio for llama.cpp: the check passed, and then the run
  gathered nothing. Now an investigation recognises the server the way the check does, and the check asks LM Studio
  what context the model is loaded with. Both guides have an LM Studio section.

## 0.1.2 (22 December 2026)
- A 12 GB card is enough now. With Gemma 4 12B an investigation took 14.6 minutes where the 27B takes about 30. It
  reads pages as well as the 27B and writes dates worse; the guides give the numbers. For 24 GB the recommended model
  is unchanged.
- Ollama works. The program asks Ollama what context the model is loaded with and refuses to start under 20,000
  tokens. Other servers with the same kind of address (LM Studio and the like) get one long test request before a
  run; that's untested.
- It starts on Windows without WSL, and its tests pass there and run with every change. No whole investigation has
  been run on Windows yet.
- One line to install: `pipx install git+https://github.com/caplian/groundswell`
- The report page (`report.html`) shows the quoted words beside each citation, leads from a quote back to the
  sentences that use it, and links each quote to the place on the source page.
- Facts are kept apart: two claims are joined only when they say the same thing, and the quote that was checked
  against the page is the quote that is stored, whole.
- Two short guides, from nothing to a first report: [Linux](docs/LINUX.md) and [Windows](docs/WINDOWS.md).
- [What was tried and not kept](docs/TRIED.md): the ideas that failed or tied, with their numbers.

If you installed 0.1.1: in the clone, `git pull` and `pip install -c constraints.txt -e .` again. Your settings stay.

## 0.1.1 (22 December 2026)
- The program is now called Groundswell (it was published as "investigator" for a few hours). The command and the
  package are `groundswell`, and the settings live in `~/.config/groundswell`.
- The old address of the repository redirects to the new one.

If you installed 0.1.0: clone again or pull, install again, and run `groundswell check` once to save the settings
under the new name.

## 0.1.0 (22 December 2026)
First public version.
- `check` tests the model server and the search, says in one line what to fix, and saves the settings.
- `ui` is a local page to ask a question, follow the work and read the report. `report "QUESTION" --out DIR` does
  the same from the terminal.
- A set-up guide with the exact model, its origin and checksums, and the server command the measurements were made
  with: [docs/SETUP.md](docs/SETUP.md).
- A whole example report, published with the result of checking all its sentences against their sources:
  [examples/](examples/).
