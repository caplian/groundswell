# What leaves your machine

Short version: the searches, the page requests and a few look-ups of names in public registers go out, and they're
all listed below. There's no telemetry. The program reports nothing to me or to anyone else.

## What goes out
- **The searches.** Each search question goes to Exa (a search service, with your key), to your SearXNG instance, or to
  both. Exa cost 0.13 to 0.21 USD an investigation in the measured runs; the program stops paying at 1 USD an
  investigation and 5 USD a calendar month. Exa's free plan gave 10 USD of credit a month when this was written
  (December 2026).
- **The page requests.** Pages are fetched from their sites from your own address, with a browser's identification,
  and the program doesn't read `robots.txt`. A person asking a few dozen pages for one question is what this was
  made for. Please don't point it at a site in bulk.
- **Public registers.** The names of the companies and people a case is about are looked up in the GLEIF register of
  legal entities and in the US Federal Register, with the program's own identification (`Groundswell/0.1`).
- **Copies.** A page its site refuses is read in the copy Exa already has, and the report marks it as a copy.
  `--no-copies` leaves such a page unread. The program never retries a refused page by pretending to be something else.
- **Company filings.** Filings are read from SEC EDGAR only if you set `SEC_CONTACT` in the environment (the contact
  address the SEC asks of automated clients). That address is sent with the requests to the SEC's hosts and with no
  other request.

## What stays
Everything else: the model, the pages read, the claims, every reply and the report. A run's folder holds no key and no network
address of yours.

[SECURITY.md](../SECURITY.md) covers the other side: what the program exposes on your machine.
