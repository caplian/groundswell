# Models and servers

The accuracy table on the [front page](../README.md#how-right-it-is) needs some small print: which model produced
those numbers, what you give up with a smaller one, and which model servers work.

## The model behind the numbers
The program was developed and measured with one model: a community fine-tune of Qwen3.8 27B with its refusals
removed, at Q4_K_M. Its file states no licence and no origin, so I don't link to it.

The guides name the base model it was made from instead, **Qwen3.8 27B** (Apache-2.0). Given the same saved pages, it
extracted 92 claims where the first model extracted 94, cited the same lines of the page for 94 in 100 of them, and
refused nothing. Its end-to-end result is the last line of the table. That run was made from a fresh install with
the guide's own commands, and the question was asked through the page.

All of this was measured on one machine: Linux, two cards with 24 GB of memory between them. A single card with
24 GB is untested.

## A smaller model, for a 12 GB card
If your card has 12 or 16 GB, take Gemma 4 12B (Apache-2.0). It was compared with the model above on the same
material.

It reads pages as well, and several times faster. Of the same 25 saved pages the program kept 92 of its claims and
98 of the other's. An outside reader, not told which was which, found 24 of 30 of its claims right and 22 of 30 of
the other's.

It writes dates worse. From the same gathered facts, 35 of 40 of its sentences were right and 2 had serious errors,
where the other had 37 right and none serious. Both errors gave the day a page was published as the day the event
happened.

One whole investigation with it, through Ollama, took 14.6 minutes where the other took 29.8. That report wasn't
checked sentence by sentence. The two guides have the files and the commands.

## Model servers
llama.cpp's `llama-server` is the one everything was measured with.

Ollama works too (measured with version 0.40.19 and the Gemma model above). The program asks Ollama what context
the model is loaded with and refuses to start under 20,000 tokens, because Ollama cuts a longer request short
without saying so.

LM Studio works from version 0.1.3, and the program asks it the same question. It was measured with its headless
version (llmster 0.1.6) and the same Gemma model. Don't use it with 0.1.2: that version passed its check with
LM Studio and then gathered nothing.

Other servers with the same kind of address get one long test request before a run. That's untested.

If you want to try another server, this is what the program needs from it: replies in a JSON schema through
`response_format`, room for at least 20,000 tokens for one request, and a model that can run with its thinking
turned off.
