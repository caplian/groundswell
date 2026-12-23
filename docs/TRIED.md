# What was tried and not kept

Ideas that were tested on this program and did not stay, with what each test gave. It is here so that the same idea
is not tested twice without a new reason, and so that a suggestion can be checked against it first.

Read it with its limits: one machine, one model family (Qwen3.8 27B), a handful of cases, questions in English.
A line says what happened here; it does not say the idea is wrong elsewhere. The last part of each line says what
would make it worth another test.

What did stay is in the code and in the README.

## Checking a claim against its page

- **Merging claims that resemble each other.** The store merged two claims when their words and numbers were close.
  In nine saved gatherings it merged 91 of 1,989 claims; of 28 merged pairs read by hand, at least 6 lost something
  (a decision later withdrawn, a day, who announced it, a "may"). Now only the same sentence is merged.
  *Again if:* a rule can tell "the same fact in other words" from "the same words with one that changes the fact".
- **Storing a quote cut at 400 characters.** 54 of 1,989 quotes were longer; some lost the words that carried the
  claim. The whole checked quote is stored now.
- **Checking the first word of a claim as a name.** The name check skips a capitalised first word. Checking it
  dropped 54 of 1,897 claims, nearly all true ("Prosecutor ...", "Approximately ...", a company named from its own
  filing). *Again if:* never as a rule on names; a swapped person is looked for when the sentence is written.
- **Accepting the subject and the speaker only when they stand near the quote** (1,200 characters before, 400
  after). Dropped 32 of 1,989 claims; all 24 read were true (testimony in the first person, a company's "we").
  *Again if:* not by distance.
- **Removing a proper name that is in none of the cited words.** Measured on 1,077 sentences: of 5 names caught,
  none was an error. *Again if:* a real wrong name gets through the present writer.
- **Treating a government press release as less than an official record.** Of 1,711 claims in nine gatherings, 20
  from official addresses read like accusations without being marked as such; 16 were read and all were real
  outcomes with their speaker. Nothing to fix. *Again if:* a case shows a statement taken for a ruling.
- **Translating quotes with a local translator** to check claims in other languages: 26 claims recovered, about 9
  of them wrong.

## Gathering

- **Bing as a search source.** About 11% of its results were about the case. Not to be repeated.
- **Changing the order in which pages are opened** (three variants): 0 to 1 more fact.
- **Fixed questions written by the model for every case:** no new fact from the list of facts a case should have.
- **Reading more parts of long pages:** the gain first credited to it came from repairing cut replies; cost 10 to
  13 minutes. *Again if:* compared with a baseline made by the same code.
- **Longer reads of official records in a short run:** they used all the time; no second round of search.
  *Again if:* the second round's time is reserved first.
- **Searching the outcome of each named accused and each open proceeding:** 93 seconds, 11 facts in 169; the final
  outcome had already come from the first question. A tie. *Again if:* on a second case, inside another test.
- **Following a page's links to the primary document:** only 9 of 131 news facts cited in reports name a document
  in their quote, and 4 of 9 known wrong days came from the company's or the regulator's own pages.
  *Again if:* a case where most facts come from news that quote documents.
- **Asking, at extraction, for the day something was said beside the day it happened:** right in 18 pairs read, but
  it cost most of the speed the line format had gained. Only the event's own day is asked for.

## Choosing and ordering the facts

- **One call to choose all the facts of a report:** lost a whole second proceeding. In batches it works.
- **Grouping facts by code and writing by theme:** exact keys make too many groups, loose keys join what differs.
- **Giving the model a free summary to write from:** two false statements, twice.
- **Making the model justify each fact it leaves out:** empty or false reasons ("already told").
- **A pass that says which facts tell the same event**, over windows of 40 facts by date: no wrong joins, but it
  missed the pairs it was made for (the same act with two days). *Again if:* the event gets its identity at
  extraction, page by page.
- **A short body** (48 facts, 1,500 words): serious errors 4 to 2, but central facts told right fell from 7 to 4;
  the room went to repeating the first page.

## Writing

- **Rules of wording added one on another** (nine versions): serious errors 7, 8, 6. They do not fall with more
  rules. Look for the step that causes the error, or fix it by code.
- **Cutting, by code, sentences of a doubtful kind or proceeding:** 35% of the cuts wrong; 4 of 4 lost important
  facts. Never cut by kind; add who says it.
- **The model rewrites the facts before writing:** 46 of 70 right (target 95%), one meaning reversed, 12 minutes
  for 100 facts. *Again if:* with a stronger model.
- **Writing from the page's sentences, not from the stored claims:** 8 serious errors in 4 chapters.
  *Again if:* with a stronger model.
- **The opening held to one publisher a sentence:** it removed one serious sentence and made another report open
  with a broken quote. What the opening lacks is something else: sources that contradict each other, and the
  weight of who publishes.
- **The earlier writer's opening on the new chapters:** preferred in 2 of 6 blind readings; better in order, days
  and sums, worse in saying why the case matters.
- **Model reasoning switched on while writing:** more repeats and withdrawals (26 against 11), 12 to 16 minutes in
  one step. *Again if:* with another model.
- **Three requests at once to write faster:** 601 to 558 seconds. A tie.

## Days

- **Taking the day of the page as the day of the event:** wrong days on the first page.
- **A narrower rule for the event's day** (only the day the claim's own quote writes): the known wrong sentences
  left, others took their place (a range told as a day, the day it was said told as the day of the act).
- **Leaving the meaning of a day to the model** (no "day of the event" on the fact's card, a rule of wording): the
  writer's own check refused 1 of 11 wrongly dated sentences. The program decides, by rule, when a day is the act's.

## Checking what was written

- **Checking a whole chapter in one call:** it did not see one person's name swapped for another's, in plain view.
- **A last reading of the whole text, only to flag:** 0 sentences changed. The check is inside each section now.
- **Asking the page who "the company" or "the inquiry" is:** flagged too much; 41 seconds.
- **Giving the writer's check the page's words around the quote, in place of the stored claim:** no gain. Of 20
  right sentences whose speaker was changed by code, the check refused 11 with the page's words and 10 without.
  What did move it was the question: asked what the sentence says that its sources do not, it refused 18 of 20
  (and 9% of sentences an outside checker had found right). Not yet in the writer. *Again if:* never the words alone.

## The model

- **Other public models on the same gatherings** (the base Qwen3.8 27B with other settings; Qwen3.6 35B-A3B): the
  writer finishes; with those settings a report took about twice as long; quality not measured. A tie until it is.
- **Smaller models for the page reading, on 25 saved pages** (claims the program's checks keep; the model in use,
  asked again, keeps 98): Gemma 4 26B-A4B keeps 73 and Qwen3.6 35B-A3B keeps 59, each from the same pages. Under
  the bar set beforehand (80% of the model in use). *Again if:* a new release of either.
- **The 27B squeezed to 9.4 GB for one 12 GB card:** it keeps no fewer claims than the full file (112 of the same
  pages, where the full file asked again keeps 98) and takes 72 seconds a page, because part of it lands in main memory beside a desktop. Too slow: the
  program gives a page 90 seconds. *Again if:* a card with nothing else on it.
- **Three requests at once to the model server:** not measured again. The program sends one request at a time;
  several at once was a tie when tried earlier.
- **Whole reports before and after the fixes to the claim store, one checker, 40 sentences each:** 32 right and no
  serious error after, 33 right and 2 serious before. A tie on right sentences; the two gatherings were made on
  different days and found different pages (48 and 59), so the difference is not the fixes' alone.
- **LM Studio taken for llama.cpp** (version 0.1.2). LM Studio answers every address it does not have with a plain
  "200" and an error text, the address this program used to recognise llama.cpp among them. The check passed, the
  investigation sent no "thinking off", the model thought until its replies were cut, and the run stopped with no
  claim after six pages. Since 0.1.3 the investigation recognises a server the way the check does. Found only by
  running a whole investigation: a check that passes is not a run.
- **LM Studio's own draft option** for the small model: refused, it wants a model file with the draft inside it.
  Through LM Studio the small model reads a page in about 5 seconds, where llama.cpp with the draft file takes 3.

## Measuring

- **Scores by single readers:** two readers differ by 4.5 points in 40 on the same report. Use blind preference
  between two reports, the facts a case should have, and serious errors counted by a checker with the sources.
- **Cheap checks by code in place of blind reading:** right in 4, 5 and 11 of 22 or 23; 80% was needed.
- **A table by model in which each model makes its own searches:** not made. Two gatherings of one question on one
  day found 59 and 48 pages; the table would measure the web of the hour as much as the model. Models are compared
  on the same saved pages and the same saved facts.
- **Giving a checker only the new report:** 5 serious errors against 2 by the checker before, with no new error.
  Each checker has its own severity: always put the earlier report beside the new one.
- **Proving a writer on cases it was tuned on:** on a case never used, readers did not prefer it. A version is
  proved only on cases never opened, and those cases are then no longer unseen.
