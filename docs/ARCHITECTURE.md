# Architecture

Reelix is deliberately split into two halves with one narrow contract between them.

```
+------------------------------ Rust (reelix) ------------------------------+
| reelix-cli      commands, progress bars, review gates, orchestration       |
| reelix-core     config, project state, storyboard schema                   |
| reelix-render   wgpu/Vulkan: 3D, 2D shapes, text, captions, post-FX         |
| reelix-encode   frame pipe -> FFmpeg Quick Sync -> MP4                     |
| reelix-bridge   runs the Python brain, parses one JSON document            |
+------------------------------ JSON contract ------------------------------+
| storyboard.json: scenes (hook, chart, bars3d, stats, cards, globe, quote,  |
| outro), captions with word timings, audio path, duration, fps             |
+------------------------------ Python (brain) -----------------------------+
| reelix_brain.plan      research -> script -> storyboard                    |
| reelix_brain.assets    TTS -> word alignment -> captions -> audio mix       |
| reelix_brain.finance   data loader -> strategies -> backtester -> metrics   |
| reelix_brain.llm       llama.cpp server client (local)                      |
| reelix_brain.research  documents, URL text, retrieval                       |
+---------------------------------------------------------------------------+
```

## Why this split

- The renderer needs deterministic, low-level GPU control and near-zero per-frame
  allocation: Rust + wgpu.
- The finance and language work lives in an ecosystem with mature numerical and ML
  libraries: Python. It runs once per video, not per frame, so Python's speed is fine.
- FFmpeg is the encoder: Intel Quick Sync encodes 1080x1920 H.264/HEVC on the iGPU while
  the CPU is free.
- The contract is a JSON file, not an in-process binding, so each side can be tested alone.

## Renderer

`Renderer` owns a wgpu device on the Vulkan backend (low-power adapter = the iGPU). One
offscreen RGBA8 target (1080x1920 by default) plus a depth texture; frames are read back
with 256-byte row padding removed and piped to FFmpeg.

Per frame, `Painter` converts the storyboard at time `t` into draw lists:

- **3D bars** - instanced cubes with a per-frame camera orbit; labels are projected with
  the same view-projection matrix.
- **2D shapes** - signed-distance rounded rects, ellipses and soft glows in one instanced
  draw. Glows also draw particles and neon chart lines.
- **Text** - glyphs rasterised by `ab_glyph` into a 2048x2048 R8 atlas, drawn as instanced
  quads. Captions are word-by-word karaoke: the active word gets a highlight pill.

Scenes are resolved by time; overlapping scenes are allowed (a caption layer is global).
Everything is deterministic: no randomness except a hash of the frame index.

## Encoding

Raw RGBA frames go to `ffmpeg -f rawvideo ... -c:v h264_qsv` on stdin. Audio (the mixed
WAV) is muxed in the same pass. If Quick Sync is unavailable the CLI falls back to
`libx264` with a visible warning - never silently.

## Brain

The Rust CLI invokes:

```
python -m reelix_brain.cli <plan|assets|voices|finance> --project <dir> [args]
```

and reads one JSON document from stdout; logs and progress go to stderr. The project
directory is the unit of work and is resumable: `project.json` tracks stage states, and
each stage writes its own artifacts (`script.json`, `storyboard.json`, `finance.json`,
`assets/...`).

## Finance

Daily OHLCV files in MetaTrader text format are loaded read-only with polars. Strategies
produce a causal target position; the backtester executes at the next open, charges
commission and slippage, and reports in-sample plus out-of-sample metrics. A
future-perturbation test mutates all bars after a cutoff and asserts that past signals and
equity are byte-for-byte unchanged - the proof that the backtest cannot see the future.

## Data flow / disk policy

- Market data: `D:\data-stocks-read-only-not-delete-anything` (never written).
- Models, cargo caches, venv, temp, output: under `D:\no-slop` (C: has almost no space).
- The repo itself contains no models and no generated media.
