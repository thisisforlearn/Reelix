# Reelix

**A local-first 9:16 Shorts studio that renders on the Intel iGPU.**

Give Reelix a topic or a script and it researches, writes, voices, designs and renders a
vertical YouTube Short - layered 3D motion graphics, data visualisation, word-by-word
captions and a soundtrack - without sending your data to a cloud AI service.

Reelix is built for one machine first: an Intel Iris Xe iGPU using **Vulkan/wgpu** for
rendering and **Intel Quick Sync** for encoding. The CPU orchestrates; the iGPU does the
heavy lifting. No Visual Studio is required - the project builds with the Rust
`x86_64-pc-windows-gnu` toolchain and MSYS2 `gcc`.

> **Not financial advice.** Finance videos show historical backtests. They do not predict
> the future and Reelix never places orders.

---

## Author & official accounts

- **Author:** Vaibhav (legal name)
- **GitHub:** <https://github.com/thisisforlearn>
- **Hugging Face:** <https://huggingface.co/neko-i-am-a-cat>
- **GitLab:** <https://gitlab.com/neko-meow>
- **License:** GNU GENERAL PUBLIC LICENSE, Version 3, 29 June 2007 (or later) -
  `Copyright © 2026 Vaibhav (Reelix)`
  Full text: [LICENSE](LICENSE) - <https://www.gnu.org/licenses/gpl-3.0.en.html>

### Official places where the code is available

1. **GitHub** - <https://github.com/thisisforlearn/Reelix> *(the most up-to-date copy)*
2. **GitLab** - <https://gitlab.com/neko-meow/Reelix> *(mirror; GitHub is always newest)*
3. **Email request**, sorted by priority:
   - a. <nekomeowpurr@proton.me>
   - b. <nekosite@proton.me> *(backup)*

### Commit rules

> The code can be committed by using the official project links in this README through:
> 1. **GitHub.com**
> 2. **by e-mail**
>
> Priority: **a.** `nekomeowpurr@proton.me` - **b.** `nekosite@proton.me` (backup).
> If you want to give a suggestion for the project, email with the subject starting with
> **suggestion** to `nekomeowpurr@proton.me`.
>
> Every commit is authored by **Vaibhav** (`nekomeowpurr@proton.me`) and published under
> the GitHub account **thisisforlearn**.

---

## What it does

```
topic / script
   -> research pack      (local docs + optional web pages + local market data + local LLM)
   -> facts sheet        (every number the video may show, computed from the backtest)
   -> script.json        (LLM-written hook/beats/payoff, validated: no number outside the facts)
   -> storyboard.json    (scene plan, timings, captions, camera moves, beat grid)
   -> assets             (local TTS, word alignment, music/SFX, polished and mixed audio)
   -> render.mp4         (wgpu/Vulkan frames -> post pass -> FFmpeg Quick Sync)
   -> package            (cover, subtitles, metadata folder; optional upload later)
```

Narration is written by the local LLM when one is running, and by a deterministic
template otherwise - either way every number on screen comes from code and is checked
against the facts sheet. Scene cuts are snapped to the music beat grid, and the visuals
pulse with the same beats the soundtrack uses.

Review gates stop the pipeline after the script, after the storyboard, and after a 5-second
preview, so nothing expensive renders without your approval. The gates are terminal prompts
plus a self-contained localhost page with **Approve / Reject** buttons.

### Video types

| Type | What it makes |
|---|---|
| `finance` | Backtest teardowns, best strategy found, why a popular strategy fails, market recaps, metric explainers - using the local market data on disk |
| `essay` | Documentary / explainer style from a topic, written by the local LLM |
| `facts` | Fast faceless facts / Shorts |
| `script` | Any text script you provide, verbatim |

Every finance Short enforces: signals execute on the **next** bar, fees and slippage are
charged, an out-of-sample slice is reported, max drawdown is disclosed, and a
"not financial advice" line is included.

---

## Hardware & requirements

Verified on the build machine:

| | |
|---|---|
| CPU | 13th Gen Intel Core i5-1335U (10 cores / 12 threads) |
| GPU | Intel Iris Xe Graphics (80 EU, Xe-LP, Vulkan 1.4, shared memory) |
| RAM | 16 GB shared with the iGPU |
| OS | Windows |
| Rust | `stable-x86_64-pc-windows-gnu` (GNU host, no Visual Studio) |
| C compiler | MSYS2 UCRT64 `gcc` |
| FFmpeg | with `h264_qsv` / `hevc_qsv` (Quick Sync) |
| Python | 3.12 (numpy, polars, soundfile, onnxruntime, faster-whisper) |

Disk note: this machine has very little free space on `C:`, so Reelix keeps cargo caches,
the Python venv, models and render output on `D:`.

---

## Quick start

```powershell
# everything stays on D:
. .\scripts\env.ps1

# Rust
cargo build --release

# Python brain (reuses the already-installed AI packages)
uv venv --system-site-packages .venv
uv pip install -e brain

# check the machine
.\target\release\reelix.exe doctor

# make a Short
.\target\release\reelix.exe make "AAPL SMA crossover" --type finance
```

### Commands

```
reelix doctor                       check GPU/Vulkan, FFmpeg QSV, Python, data, disk
reelix make <topic|script.md>        plan -> gates -> voice -> preview -> render
    --type finance|essay|facts      auto-detected when omitted
    --style <name>                 cinematic | tech | finance | documentary
    --fps 30|60
    --no-gates                     fully automatic
    --dry-run                      research + script + storyboard only
reelix preview <project> --gate script|storyboard|final [--port N] [--no-open]
reelix render <project> [--preview]  render an existing project
reelix queue topics.txt             batch mode, one topic per line
reelix voices                       audition the TTS voices
```

Every long step has a progress bar with ETA.

---

## Configuration

`reelix.toml` holds the render size, fps, codec, model paths and finance costs. API keys,
if ever used, live in `.env` (git-ignored) - never in the repo. Reelix runs fully local by
default.

### Local LLM (essay / facts scripts)

Finance videos and `--script` inputs need no LLM. For LLM-written scripts, build
llama.cpp with Vulkan once, then let Reelix start its server:

```powershell
.\target\release\reelix.exe llm          # starts llama-server with the configured model
```

It runs `tools\llama.cpp\build\bin\llama-server.exe` with `-ngl 99 -c 4096 --reasoning off`.
`--reasoning off` matters: with reasoning on, a small model can spend its whole token
budget thinking and return no answer. The server address is `[llm].server` in
`reelix.toml`. Keep the server window open while `reelix make ... --type essay` runs.

---

## Quality

Reelix is held to a strict bar: deterministic renders, golden-frame checks, a future-
perturbation proof for the backtester, `cargo fmt` / `clippy` / tests, and
`ruff` / `ty` / `pyright` / `pytest` on the Python side. The audit log and the exact
commands live in [docs/QUALITY.md](docs/QUALITY.md).

See also: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md),
[docs/RESEARCH.md](docs/RESEARCH.md), [docs/FINANCE.md](docs/FINANCE.md),
[docs/STYLES.md](docs/STYLES.md).

---

## License

GNU General Public License v3.0 or later. See [LICENSE](LICENSE).

`Copyright © 2026 Vaibhav (Reelix)`
