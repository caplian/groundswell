# Setting up

From nothing to a first report. Every claim on this page is marked **measured** (it was done on the machine the
program was developed on) or **untested** (it should work and nobody has tried it).

The measured machine: Linux, two graphics cards with 12 GB of memory each (24 GB together), Python 3.14,
llama.cpp v1.2.0 (build 13368). **A single card with 24 GB: untested.**

**Other systems.** The program runs on Linux. On Ubuntu 24.04 (Python 3.12) it installs by the commands below, its
tests pass and `check` passes against the model server: measured; no investigation was run there. **Windows:** it does not run natively (it says so in one line); install
it inside WSL2, where it is a Linux program: untested. The model server can stay on Windows if WSL2 can reach its
address. **macOS:** untested.

## 1. The program
```
git clone https://github.com/caplian/investigator.git
cd investigator
python3 -m venv .venv
.venv/bin/pip install -c constraints.txt -e .
```
Python 3.12 or later (3.14 measured; on 3.12 and 3.13 the program's own tests pass, no investigation was run). `constraints.txt` holds the version of every package
the measured runs used. The commands below are written `investigator ...`; without activating the environment that is
`.venv/bin/investigator ...`.

## 2. The model server
The program talks to **llama.cpp's `llama-server`** and to nothing else in this version: it asks for replies in a JSON
schema and reads the server's `/props` and `/slots`. Ollama and LM Studio are recognised and refused with a line that
says so.

**llama.cpp:** v1.2.0 (build 13368) or later, built for your cards. Measured: that version. Earlier ones: untested.
See <https://github.com/ggml-org/llama.cpp> for how to build or download it.

**The model:** Qwen3.8 27B at Q4_K_M, with its small draft file (it makes the replies faster and does not change them).
Both come from <https://huggingface.co/ggml-org/Qwen3.8-27B-GGUF>, whose model card gives the licence as Apache-2.0
(read on 22 December 2026). The addresses below name the exact revisions that were measured:

```
curl -L -o Qwen3.8-27B-Q4_K_M.gguf \
  https://huggingface.co/ggml-org/Qwen3.8-27B-GGUF/resolve/a316ea527fde32c12487be7574e2db5ac2ad2a7e/Qwen3.8-27B-Q4_K_M.gguf
curl -L -o mtp-Qwen3.8-27B-Q4_0.gguf \
  https://huggingface.co/ggml-org/Qwen3.8-27B-GGUF/resolve/04022f64f79dd60cc01a1916a0021683f6bf5a06/mtp-Qwen3.8-27B-Q4_0.gguf
sha256sum Qwen3.8-27B-Q4_K_M.gguf mtp-Qwen3.8-27B-Q4_0.gguf
```
| File | Size | sha256 |
|---|---|---|
| `Qwen3.8-27B-Q4_K_M.gguf` | 19.0 GB | `c600de0300ae8a0eb3a6c0b8b5561b8b96f16bd2c863c2a66c42de29d391a747` |
| `mtp-Qwen3.8-27B-Q4_0.gguf` | 1.7 GB | `98a72f16e648f77e15b3dcfc7828702e2211f05b95777cb27dc85cb87e621db4` |

**Starting it** (measured):
```
llama-server -m Qwen3.8-27B-Q4_K_M.gguf --model-draft mtp-Qwen3.8-27B-Q4_0.gguf --spec-type draft-mtp \
    --ctx-size 49152 --parallel 3 --kv-unified --reasoning off \
    --flash-attn on --cache-type-k q8_0 --cache-type-v q8_0 \
    --batch-size 1024 --ubatch-size 256 --checkpoint-min-step 1024 \
    --alias qwen3.8-27b --host 127.0.0.1 --port 8080
```
- `--ctx-size 49152 --parallel 3 --kv-unified`: three requests at a time share 49,152 tokens. The program needs at
  least 20,000 tokens for one request; its largest measured requests were under 12,000 tokens in the gathering and
  about 18,000 in the writing, reply included. With less memory, lower `--parallel` first (the gathering gets slower, nothing else changes):
  untested below three.
- `--reasoning off`: the gathering was measured with the model's thinking off. The program also asks for this in every
  request, together with the sampling it was measured with (top-p 0.8, top-k 20, min-p 0, presence penalty 1.5), so
  those need not be set on the server.
- `--flash-attn on --cache-type-k q8_0 --cache-type-v q8_0`: the memory of the conversation is kept at 8 bits, which
  is what makes 49,152 tokens fit beside the model in 24 GB. The measured runs had it so. Started this way the server
  held 20.3 GB of graphics memory in all (8.5 GB on one card, 11.8 GB on the other): measured.
- llama.cpp places the model on the cards it finds. The measured machine has one NVIDIA and one AMD card, and two more
  options named them and left a margin free on each: `--device CUDA0,Vulkan1 --fit-target 1536,512` (megabytes for
  the first and the second card). Leave them out unless the server picks the wrong cards or runs out of memory.
- Keep `--host 127.0.0.1`: the server has no password.
- Leave the cards to it while an investigation runs. Another program that takes their memory (a second model, a game)
  can stop the server in the middle; what to do then is under "If it stops" below.

## 3. The search
The program needs one of these; the results on the front page were all measured with the first.

**An Exa key (measured).** Exa is a paid search service: make an account at <https://exa.ai>, create a key, and put it
alone in a file only you can read:
```
printf '%s\n' 'YOUR-KEY' > ~/.config/exa-key
chmod 600 ~/.config/exa-key
```
An investigation cost between 0.13 and 0.21 USD in the measured runs. The program keeps its own count in
`~/.local/share/investigator/paid-search.jsonl` and stops paying at 1 USD for one investigation and at 5 USD for one
calendar month (about 25 investigations); `--search-month-usd N` on `report` or `ui` changes the month's limit. The
same file keeps each search's answer for 7 days: the same question asked again within a week is not paid twice, and
does not see what was published since. The key is read from that file (or from `EXA_API_KEY` in the environment) when a search is made; it is
never written to a run's folder, to the settings file or to the page.

**A SearXNG instance (untested as the only search).** Give its address with `--searx URL`; its settings must allow
the JSON format (`search: formats: [html, json]`). With both, Exa is asked first and SearXNG's news engine beside it.

## 4. Check, once
```
investigator check --model http://127.0.0.1:8080 --model-name qwen3.8-27b --exa-key-file ~/.config/exa-key
```
It asks the server what it is and how many tokens a request gets, makes one search (about half a cent with Exa), and
prints one line for each thing to fix. With nothing to fix it saves the addresses and the path of the key file in
`~/.config/investigator/config.toml`, and the other commands need no options. An option given on a command line always
comes first.

## 5. A first investigation
**With the page:**
```
investigator ui
```
It prints an address: open it in your browser. The address works once and lets that browser in for a week, or until
the command is stopped; start the command again for a new one. Write the question, press *Investigate*, and leave it:
the page shows how far the gathering is, and then the report. Investigations are kept in the folder `investigations/`
where the command was started. Closing the terminal does not stop a running investigation.

On a machine without a screen, the page stays on that machine's own address: reach it from yours with
`ssh -L 8600:127.0.0.1:8600 THAT-MACHINE` and open the printed address in your browser.

**In the terminal:**
```
investigator report "Investigate the collapse of Wirecard and what happened to its executives" --out runs/wirecard
```
One line a minute says how far it is. At the end `runs/wirecard/report.md` is the report and `report.html` the same as
a page.

**How long (measured, on the machine above):** 30 to 37 minutes with the model the program was developed with: 23 to
25 for the gathering and 8 to 13 for the writing. With the model named on this page, one measured run: 38 minutes (25 and
12).

**If it stops.** The gathering is not resumed: a new run makes its searches, and pays for them, again. The writing is:
run the same `report` command on the same folder (or press *Write the report* on the page) and it goes on from the
replies already saved, with the same model. If the model server stops answering in the middle of the writing, the
report is still written from what it had, and both the terminal and the page say that parts may be missing: start
the server again and do the same (on the page: *Write the report again*); only what is missing is asked.

**What it writes on your disk.** The folder of each investigation (pages read, claims, replies, the report);
`~/.config/investigator/config.toml` (the settings `check` saved); `~/.local/share/investigator/paid-search.jsonl`
(what the paid search cost and answered). Nothing else. To remove the program, delete those and the cloned folder.

## 6. Reading a report
- A program wrote the report and it can be wrong: `report.html` says so under its title, and the section **Quotes**
  at the end of `report.md` opens with the same words. Take them as the truth about the report.
- Every sentence ends with the facts it rests on, like `[C12, C31]`. The section **Quotes** at the end gives, for each
  of them, the words copied from the page and the page's address. Read a sentence against its quotes before relying on
  it; in `report.html` each number is a link to its quote.
- "reported" before a date in the timeline means: the day something was said or published, not the day it happened.
- **What is not known** lists what the sources did not answer. It is part of the result.
- The known limits, with how often each was seen, are in the README. On cases it had never seen, between one and
  three sentences in forty had a serious error.
