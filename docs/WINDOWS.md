# Windows: from nothing to a first report

**Read this first.** The program is made to start on Windows 10 and 11 without WSL, and its tests pass on Windows
Server (Python 3.12: **measured**, and run again with every change). **No whole investigation has been run on Windows yet:
untested.** If you try it, please report what happened: <https://github.com/caplian/groundswell/issues>.

Every command below is for **PowerShell** (press Start, type `powershell`). [SETUP.md](SETUP.md) has the long form of
every step.

You need: a graphics card with 12 GB of memory or more, about 20 GB of disk, and a key of the search service Exa (an
investigation costs 0.13 to 0.21 USD; Exa's free plan gave 10 USD of credit a month when this was written, December
2026).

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

Whatever the card: the program needs room for 20,000 tokens in one request, and the commands below set 24,576. Your
card also drives your screen: leave about 1 GB of it free. A browser with video or a game beside the model can stop
the server in the middle of an investigation.

## 2. The model server
Three ways. Ollama is the shorter one on Windows.

### A. Ollama
**Measured on Linux** with Ollama 0.40.19 and Gemma 4 12B: the same 25 saved pages read through it gave 94 claims kept (92 through llama.cpp), about 5 seconds a page, no reply lost; and one whole investigation ran through it from question to report in 14.6 minutes, 119 requests, none lost. **On Windows: untested.**

Install Ollama from <https://ollama.com/download>, then close PowerShell and open it again (an open window does not
see a program installed after it). Go to the folder where you want the model file (for example `cd $HOME\Downloads`)
and download it (7.0 GB):
```
curl.exe -L -o gemma-4-12b-it-qat-q4_0.gguf https://huggingface.co/google/gemma-4-12B-it-qat-q4_0-gguf/resolve/29d097773436b69ff9feafd636ab4cf873786537/gemma-4-12b-it-qat-q4_0.gguf
```
and give it to Ollama under a name, from that same folder:
```
Set-Content -Path Modelfile -Encoding ascii -Value 'FROM ./gemma-4-12b-it-qat-q4_0.gguf'
ollama create gemma-4-12b -f Modelfile
```
The program asks Ollama what context the model is loaded with and refuses to start under 20,000 tokens, because
Ollama cuts a longer request without saying so. Ollama's own default is 4,096: **the context has to be set before
Ollama starts.**
```
setx OLLAMA_CONTEXT_LENGTH 24576
```
Then quit Ollama (its icon near the clock, *Quit Ollama*) and start it again from the Start menu. Ollama's address is
`http://127.0.0.1:11434`, and the model's name in step 5 is `gemma-4-12b`.

### B. LM Studio
It needs version 0.1.3 of this program or later (`groundswell --version` says which you have; `pipx install --force git+https://github.com/caplian/groundswell` brings the latest). **Measured on Linux** with LM Studio's version without a
window (llmster 0.1.6) and Gemma 4 12B: the same 25 saved pages read through it gave 91 claims kept (90 through llama.cpp without the draft file, 92 with it), about 5 seconds a page, no reply lost; and one whole investigation ran through it from question to report in 14.8 minutes, 171 requests, none lost. **On Windows: untested.**

Install LM Studio from <https://lmstudio.ai>, open it once, then close PowerShell and open it again. Download the
Gemma file as in A and, from that same folder:
```
lms import "$PWD\gemma-4-12b-it-qat-q4_0.gguf" --user-repo local/gemma-4-12b -y
lms load gemma-4-12b --context-length 24576 --parallel 1 --gpu max
lms server start
```
The first line moves the file into LM Studio's own folder. LM Studio's address is `http://127.0.0.1:1234`, and the
model's name in step 5 is `gemma-4-12b` (`lms ls` shows it). The same can be done in LM Studio's window: load the
model with a context length of 24,576 and start the server in its *Developer* page. Left to itself LM Studio loads a
model at the first request with too little room (8,192 tokens, measured on Linux): the program asks LM Studio what
the model is loaded with and refuses to start under 20,000, with the commands that fix it. **After a restart of the
machine** run the second and third lines again (the import is done once).

### C. llama.cpp
```
winget install llama.cpp
```
installs `llama-server` (**untested** here; the measured server was llama.cpp v1.2.0, build 13368, on Linux). Close
PowerShell and open it again afterwards. Ready builds for NVIDIA, AMD and Intel cards are also at
<https://github.com/ggml-org/llama.cpp/releases>.

Go to the folder where you want the model files (for example `cd $HOME\Downloads`); the commands below download
them there, and the server is started from that same folder.

**For a card of 8 to 16 GB** (the files, then the server):
```
curl.exe -L -o gemma-4-12b-it-qat-q4_0.gguf `
  https://huggingface.co/google/gemma-4-12B-it-qat-q4_0-gguf/resolve/29d097773436b69ff9feafd636ab4cf873786537/gemma-4-12b-it-qat-q4_0.gguf
curl.exe -L -o mtp-gemma-4-12B-it-Q4_0.gguf `
  https://huggingface.co/ggml-org/gemma-4-12B-it-GGUF/resolve/501d13dba70e3c02b1b12c78fd9e6b08ad413960/mtp-gemma-4-12B-it-Q4_0.gguf
```
| File | Size | sha256 |
|---|---|---|
| `gemma-4-12b-it-qat-q4_0.gguf` | 7.0 GB | `93567e57a8fe10b23569b9d9ec38cd005deedf71e29477c421a4b83f418a538b` |
| `mtp-gemma-4-12B-it-Q4_0.gguf` | 0.3 GB | `b894e614824dfc2746b26d3c3ba78c50000a464382682502392b4325257b7602` |

Both model cards give the licence as Apache-2.0 (read on 22 December 2026).

```
llama-server -m gemma-4-12b-it-qat-q4_0.gguf --model-draft mtp-gemma-4-12B-it-Q4_0.gguf --spec-type draft-mtp `
    --ctx-size 24576 --parallel 1 --jinja --reasoning off `
    --flash-attn on --cache-type-k q8_0 --cache-type-v q8_0 `
    --batch-size 1024 --ubatch-size 256 --checkpoint-min-step 1024 `
    --alias gemma-4-12b --host 127.0.0.1 --port 8080
```
**Measured** (Linux, one 12 GB card): started this way the server took 7.7 GB of the card. The draft file makes the
replies about twice as fast and does not change what is kept (92 claims with it, 90 without, of the same pages).
The program sends one request at a time, so `--parallel 1` loses nothing.

**For 24 GB:** the files and the command of [SETUP.md](SETUP.md#2-the-model-server), which are the measured ones.

Keep `--host 127.0.0.1`: the server has no password. Leave its window open: closing it stops the server, and steps
5 and 6 need it running. Use a second PowerShell window for the steps below.

## 3. Python and the program
```
winget install Python.Python.3.12
winget install Git.Git
```
(Git is needed to install the program from its address.) Close PowerShell and open it again, then:
```
py -m pip install --user pipx
py -m pipx ensurepath
```
Close and open PowerShell once more, then:
```
pipx install git+https://github.com/caplian/groundswell
```
The command `groundswell` now works in any new PowerShell window.

## 4. The search key
Make an account at <https://exa.ai>, create a key, and put it alone in a file in your own folder:
```
Set-Content -Path $HOME\exa-key.txt -Encoding ascii -Value 'YOUR-KEY'
```
The program reads the key from that file when it searches and never writes it anywhere else. It stops paying at
1 USD for one investigation and at 5 USD for one calendar month.

## 5. Check, once
With Ollama:
```
groundswell check --model http://127.0.0.1:11434 --model-name MODEL --exa-key-file $HOME\exa-key.txt
```
With llama.cpp the address is `http://127.0.0.1:8080`, with LM Studio `http://127.0.0.1:1234`. `MODEL` is the name you gave in step 2: `gemma-4-12b` with
the commands above (`qwen3.8-27b` with the 27B of SETUP.md). The model server must be running. The check makes one
search (about half a cent) and prints one line for each thing to fix. With nothing to fix it saves the settings in
`.config\groundswell\config.toml` in your own folder, and the next commands need no options.

## 6. A first investigation
```
groundswell ui
```
It prints the address of a page on your own machine. Open it in your browser, write the question, wait, read the
report. **Leave the PowerShell window open: on Windows, closing it stops the investigation.**

In PowerShell instead of the page:
```
groundswell report "Investigate the collapse of Wirecard and what happened to its executives" --out runs\wirecard
```
`runs\wirecard\report.html` is the report as a page: each citation opens the quote it rests on and a link to the place
on the source page.

## If something goes wrong
- **`groundswell` is not recognised:** open a new PowerShell window; if it still is not, run `py -m pipx ensurepath`
  again and sign out and in.
- **`check` says the server cuts long requests, or names a context under 20,000:** the model was loaded with too
  little room. Ollama: set the context as in step 2 and start Ollama again. llama.cpp: `--ctx-size 24576`. LM Studio:
  `lms unload --all`, then the `lms load` line of step 2.
- **`lms` is not recognised:** open LM Studio once and a new PowerShell window; if it still is not, LM Studio's own
  remedy is `cmd /c %USERPROFILE%\.lmstudio\bin\lms.exe bootstrap` (**untested**).
- **The server stops in the middle:** the card ran out of memory. Close what else uses it and start the server again.
  If it stopped during the writing, the same `report` command with the same `--out` goes on from where it stopped.
  If it stopped during the gathering, a new run makes its searches, and pays for them, again.
- **Slow (a page takes over a minute):** part of the model is in main memory. Take the smaller model of the table.
- **Windows asks whether to let the program through the firewall:** it only listens on your own machine
  (`127.0.0.1`); you can refuse.
