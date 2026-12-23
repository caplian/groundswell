# Linux: from nothing to a first report

A short path for one machine. [SETUP.md](SETUP.md) has the long form of every step and says how each thing was
measured. Here too a line is marked **measured** (done on the machine the program was developed on: Linux, an NVIDIA
card and an AMD card of 12 GB each) or **untested**.

You need: a graphics card with 12 GB of memory or more, Python 3.12 or later, about 20 GB of disk, and a key of the
search service Exa (an investigation costs 0.13 to 0.21 USD; Exa's free plan gave 10 USD of credit a month when this
was written, December 2026).

## 1. Choose the model for your card

Three words used below. *Context*: how much text the model can hold at once; the program needs room for about
20,000 tokens, roughly 15,000 words. *Draft file*: a small second file that makes the model answer faster and does
not change its answers. *Q4_K_M, q4_0*: how far the model file was compressed; smaller numbers are smaller files.

| Your card | Model | What was measured |
|---|---|---|
| 24 GB, or two cards of 12 GB | **Qwen3.8 27B**, Q4_K_M, with its draft file (19.0 GB + 1.7 GB) | **Measured** on two 12 GB cards: the last line of the table on the [front page](../README.md#how-right-it-is); the other lines are a fine-tune of it. One 24 GB card: untested. |
| 12 GB or 16 GB | **Gemma 4 12B**, QAT q4_0, with its draft file (7.0 GB + 0.3 GB) | **Measured** on one 12 GB card, step by step (below). One whole investigation was run with it, through Ollama: 14.6 minutes from question to report (29.8 with the 27B on the same question), 98 pages read, no request lost; that report was not checked sentence by sentence. |
| 8 GB | the same | **Measured** by holding a 12 GB card to what an 8 GB card with a desktop on it gives: the model does not fit whole (5.6 GB on the card, the rest in main memory) and runs about five times slower (12 tokens a second against 71; half a minute and more for a page of text). It works; an investigation would take hours, not half an hour: **untested** as a whole. |

**What the smaller model costs you** (measured on 22 December 2026 against the 27B the program was developed with, a
fine-tune of the one in the table: see [MODELS.md](MODELS.md)):
- *Reading pages:* as good. On the same 25 saved pages the program kept 92 of its claims and 98 of the 27B's; an
  outside reader, not told which was which, found 24 of 30 of its claims right and 22 of 30 of the 27B's.
- *Writing:* weaker on dates. From the same gathered facts, an outside check of 40 sentences found 35 right and 2
  serious errors in its report, 37 right and none in the 27B's. Both serious errors gave the day a page was published
  as the day the event happened. It also repeated itself more, and left one quotation untranslated.
- *Time:* much faster. 3 to 5 seconds a page against 17, and the report written in 4 minutes against 10.

So on a small card the reports are usable and their dates deserve a second look: each date in a report has the quote
beside it, one click away.

Not recommended, tried on the same pages: Gemma 4 26B-A4B (73 claims kept) and Qwen3.6 35B-A3B (59). A 27B squeezed
to 9.4 GB reads as well as the full one and takes over a minute a page on a 12 GB card, because part of it lands in
main memory. A 13 GB quantisation of the 27B reads as well as the full one and took 15.0 GB over two cards: too much
for a 16 GB card that also drives a screen; on one 16 GB card it is untested.

Whatever the card: the program needs room for 20,000 tokens in one request, and the commands below set 24,576. Leave
about 1 GB of the card free if the same card drives your screen: a desktop, a browser and a video call take that much,
and a card that runs out stops the server in the middle of an investigation.

## 2. The model server
Three ways. The first is the one the program was developed with; all three were measured.

### A. llama.cpp
Take a ready Linux build from <https://github.com/ggml-org/llama.cpp/releases> (the one for your card: CUDA for
NVIDIA, Vulkan for AMD and Intel), v1.2.0 (build 13368) or later, and unpack it; `llama-server` is inside.
(**Measured**: that version, built on the machine. The ready builds, and `brew install llama.cpp`: **untested** here.)

Download the model files into one folder and start the server from that folder.

**For a card of 8 to 16 GB** (the files, then the server):
```
curl -L -o gemma-4-12b-it-qat-q4_0.gguf \
  https://huggingface.co/google/gemma-4-12B-it-qat-q4_0-gguf/resolve/29d097773436b69ff9feafd636ab4cf873786537/gemma-4-12b-it-qat-q4_0.gguf
curl -L -o mtp-gemma-4-12B-it-Q4_0.gguf \
  https://huggingface.co/ggml-org/gemma-4-12B-it-GGUF/resolve/501d13dba70e3c02b1b12c78fd9e6b08ad413960/mtp-gemma-4-12B-it-Q4_0.gguf
```
| File | Size | sha256 |
|---|---|---|
| `gemma-4-12b-it-qat-q4_0.gguf` | 7.0 GB | `93567e57a8fe10b23569b9d9ec38cd005deedf71e29477c421a4b83f418a538b` |
| `mtp-gemma-4-12B-it-Q4_0.gguf` | 0.3 GB | `b894e614824dfc2746b26d3c3ba78c50000a464382682502392b4325257b7602` |

Both model cards give the licence as Apache-2.0 (read on 22 December 2026).

```
llama-server -m gemma-4-12b-it-qat-q4_0.gguf --model-draft mtp-gemma-4-12B-it-Q4_0.gguf --spec-type draft-mtp \
    --ctx-size 24576 --parallel 1 --jinja --reasoning off \
    --flash-attn on --cache-type-k q8_0 --cache-type-v q8_0 \
    --batch-size 1024 --ubatch-size 256 --checkpoint-min-step 1024 \
    --alias gemma-4-12b --host 127.0.0.1 --port 8080
```
**Measured** (Linux, one 12 GB card): started this way the server took 7.7 GB of the card. The draft file makes the
replies about twice as fast and does not change what is kept (92 claims with it, 90 without, of the same pages).
The program sends one request at a time, so `--parallel 1` loses nothing.

**For 24 GB:** the files and the command of [SETUP.md](SETUP.md#2-the-model-server), which are the measured ones.

Keep `--host 127.0.0.1`: the server has no password. `--reasoning off` matters: the program was measured with the
model's thinking off. Leave the terminal open: closing it stops the server, and steps 5 and 6 need it running. Use a
second terminal for the steps below.

### B. Ollama
**Measured** with Ollama 0.40.19 and Gemma 4 12B: the same 25 saved pages read through it gave 94 claims kept (92 through llama.cpp), about 5 seconds a page, no reply lost; and one whole investigation ran through it from question to report in 14.6 minutes, 119 requests, none lost.

Install Ollama from <https://ollama.com/download> and download the Gemma file as in A (the draft file is not used
by Ollama).

The program asks Ollama what context the model is loaded with and refuses to start under 20,000 tokens, because
Ollama cuts a longer request without saying so. Ollama's own default is 4,096: **the context has to be set before
Ollama starts.** The installer starts Ollama as a service with the default, so stop that one and start your own, in a terminal
you leave open:
```
sudo systemctl stop ollama
OLLAMA_CONTEXT_LENGTH=24576 ollama serve
```
In a second terminal, in the folder with the file, give the model to Ollama under a name:
```
printf 'FROM ./gemma-4-12b-it-qat-q4_0.gguf\n' > Modelfile
ollama create gemma-4-12b -f Modelfile
```
(**Measured** this way, with an Ollama started by hand.) To keep the installer's service instead, give it the same
variable: `sudo systemctl edit ollama.service`, add `Environment="OLLAMA_CONTEXT_LENGTH=24576"` under `[Service]`,
then `sudo systemctl restart ollama`, and run the two lines above after that (**untested**). Ollama's address is
`http://127.0.0.1:11434`.

### C. LM Studio
**Measured** with LM Studio's version without a window (llmster 0.1.6) and Gemma 4 12B: the same 25 saved pages read through it gave 91 claims kept (90 through llama.cpp without the draft file, 92 with it), about 5 seconds a page, no reply lost; and one whole investigation ran through it from question to report in 14.8 minutes, 171 requests, none lost. It needs version 0.1.3 of this program or later: 0.1.2 passed its check with LM Studio and then gathered nothing. `groundswell --version` says which you have; `pipx install --force git+https://github.com/caplian/groundswell` brings the latest.

Install it with LM Studio's own line, then open a new terminal (if `lms` is not found there, it is
`~/.lmstudio/bin/lms`):
```
curl -fsSL https://lmstudio.ai/install.sh | bash
```
Download the Gemma file as in A (the draft file is not used: LM Studio's draft option wants a model file with the
draft inside it, and refused this one). Then, in the folder with the file:
```
lms daemon up
lms import "$PWD/gemma-4-12b-it-qat-q4_0.gguf" --symbolic-link --user-repo local/gemma-4-12b -y
lms load gemma-4-12b --context-length 24576 --parallel 1 --gpu max
lms server start
```
Give the file's whole path, as above: with a bare file name the link LM Studio makes points at itself. The file
stays where you downloaded it (LM Studio keeps a link to it): do not move or delete it. The model takes 7.6 GB of
the card this way. LM Studio's address is `http://127.0.0.1:1234`, and the model's name in step 5 is
`gemma-4-12b` (`lms ls` shows it). To stop: `lms server stop`, then `lms daemon down`. **After a restart of the
machine** run the first, third and fourth lines again (the import is done once).

Left to itself LM Studio loads a model at the first request with 8,192 tokens, too few. The program asks LM Studio
what the model is loaded with and refuses to start under 20,000, with the two commands that fix it.

With LM Studio's window (the desktop program) instead: load the model with a context length of 24,576 and start
the server in its *Developer* page. **Untested.**

Other servers with the same kind of address: the program tries them with one long request and says what to fix.
**Untested.**

## 3. The program
```
pipx install git+https://github.com/caplian/groundswell
```
(`uv tool install git+https://github.com/caplian/groundswell` does the same.) No pipx: `sudo apt install pipx` on
Debian and Ubuntu, `sudo dnf install pipx` on Fedora, `sudo pacman -S python-pipx` on Arch, then `pipx ensurepath` and
a new terminal.

## 4. The search key
Make an account at <https://exa.ai>, create a key, and put it alone in a file only you can read:
```
mkdir -p ~/.config
printf '%s\n' 'YOUR-KEY' > ~/.config/exa-key
chmod 600 ~/.config/exa-key
```
The program stops paying at 1 USD for one investigation and at 5 USD for one calendar month.

## 5. Check, once
```
groundswell check --model http://127.0.0.1:8080 --model-name MODEL --exa-key-file ~/.config/exa-key
```
`MODEL` is the name you gave the server (`--alias`) or Ollama (`ollama create NAME`): `gemma-4-12b` with the commands
above (`qwen3.8-27b` with the 27B of SETUP.md). With Ollama the address is `http://127.0.0.1:11434`, with LM Studio
`http://127.0.0.1:1234`. The model server
must be running. The check makes one search (about half a cent) and prints one line for each thing to fix.
With nothing to fix it saves the settings, and the next commands need no options.

## 6. A first investigation
```
groundswell ui
```
It prints the address of a page on your own machine. Open it, write the question, wait, read the report. In the
terminal instead:
```
groundswell report "Investigate the collapse of Wirecard and what happened to its executives" --out runs/wirecard
```
`runs/wirecard/report.html` is the report as a page: each citation opens the quote it rests on and a link to the place
on the source page.

## If something goes wrong
- **`check` says the server cuts long requests, or names a context under 20,000:** the model was loaded with too
  little room. llama.cpp: `--ctx-size 24576`. Ollama: start it with `OLLAMA_CONTEXT_LENGTH=24576`. LM Studio:
  `lms unload --all`, then the `lms load` line of step 2.
- **The server stops in the middle:** the card ran out of memory. Close what else uses it (a browser with video, a
  game) and start the server again. If it stopped during the writing, the same `report` command with the same
  `--out` goes on from where it stopped. If it stopped during the gathering, a new run makes its searches, and pays
  for them, again.
- **Slow (a page takes over a minute):** part of the model is in main memory. Take the smaller model of the table.
- **A site refuses its pages:** the program does not insist and does not disguise itself; it reads what the search
  service kept of the page and marks it so.
- Anything else: `groundswell check` again, and [SETUP.md](SETUP.md), section "If it stops".
