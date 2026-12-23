# How it works

```mermaid
flowchart LR
    Q([A question]) --> P[Plan] --> G[Gather] --> W[Write as one story] --> S[Show the quotes] --> R([The report])
```

1. **Plan** (`plan.py`). The question becomes a premise, parties and a list of sub-questions.
2. **Gather** (`gatherer.py`, `search.py`, `fetch.py`, `records.py`). Each sub-question is searched, pages and
   official records are read, and the model extracts claims. A claim is kept only with a quote found on its page
   (`claims.py`, `claim_rules.py`).
3. **Write as one story** (`story.py`, `story_fields.py`, `story_context.py`). The writer chooses the facts, plans
   sections, writes one sentence per event, with its source, has the model check every sentence against the quotes
   it cites, and adds an opening, a timeline and what is not known. Days, figures, order and who published are
   settled by code before the model writes. The day of an act is given only when the quote itself gives that day.
   The day something was said, announced or published is printed in the timeline as "reported".
4. **Show the quotes** (`quotes.py`). The quote and the address of every cited fact are added to the report, and the
   report is written again as one page.

## The commands
`report` runs steps 1 to 4. `write` runs 3 and 4 over a saved gathering. `check` (`preflight.py`, `settings.py`)
tests the set-up, and `ui` (`ui.py`) is the local page.

`investigate` runs the gathering and then an older, longer writer with its own analysis (`analysis.py`,
`section_writer.py`, `proceedings.py`, `cross.py`, `render.py`).

`pipeline.py` runs the stages and saves each one. `__main__.py` is the command line; `groundswell report --help`
lists the options.

If you're thinking of changing any of this, read [TRIED.md](TRIED.md) first. It lists the ideas that were tested and
not kept, with what each test gave.
