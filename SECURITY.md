# Security

## Reporting a problem
Report a vulnerability privately through GitHub: on the repository's page, **Security** → **Report a vulnerability**.
Please do not open a public issue for it. Say what you did, what happened, and the version (`pip show investigator`).
This is a small project kept by one person: expect an answer within about two weeks.

## What the program exposes
- **The local page** (`investigator ui`) listens on 127.0.0.1 only. It is opened with an address that carries a code
  which works once and is exchanged for a cookie; it answers only requests that name this machine as their host,
  accepts a change only from its own page, runs no script and loads nothing from outside. It has no accounts: it is
  made for a machine with one user. Anyone who can run programs as you on that machine can use it. The folder of
  investigations it creates is yours alone; a folder given to `report --out` gets your usual permissions.
- **The model server** is yours. Keep it on 127.0.0.1: llama.cpp's server has no password by default.
- **The search key** is read from a file or from the environment when a search is made. It is never written to a run's
  folder, to the settings file or to the page. `investigator check` warns when the key file can be read by other users.
- **Pages from the web are untrusted input.** Their text is given to the model as material to quote; a page can try
  to tell the model what to write. What limits the harm: a claim is kept only with words found on its page, every
  sentence is checked against the quotes it cites, and the report shows those quotes. The program runs no code from a
  page and no tool on the model's request. Text from pages is escaped wherever it is shown (in `report.md` a quote cannot become a tag or an
  image), and only http(s) addresses become links.
- **The program fetches only public addresses**: an address that resolves to this machine or to a private network is
  refused, also after a redirect.

## What leaves the machine
See "What leaves your machine" in the README.
