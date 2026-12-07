# Research notes

Why Reelix is built the way it is. These are the working assumptions, not marketing.

## 1. Programmatic video

The field has four credible approaches:

| Approach | Strength | Weakness for Reelix |
|---|---|---|
| Remotion / Motion Canvas (TS + headless browser) | best motion-graphics ergonomics | Node + Chromium is heavy, and rendering through a browser gives less control over the iGPU |
| Manim / Blender scripting | beautiful math/3D animation | slow per frame, awkward for data-driven Shorts |
| MoviePy | easy | slow, CPU-bound frame composition |
| Raw FFmpeg filter graphs | very fast encode | rigid; hard to do typography and 3D |

Reelix chooses a fourth-era approach: a **purpose-built wgpu renderer** with a small scene
language. It keeps the speed of the GPU and the design control of a real renderer without
shipping a browser.

## 2. The Intel iGPU as the target

The build machine has an Intel Iris Xe (Xe-LP, 80 EU, 640 shading units, ~1.25 GHz,
shared LPDDR4x memory, dual channel). That is not a toy: it has full Vulkan 1.4 compute and
render support. The limits that matter are **memory bandwidth** (shared with the CPU) and
**workgroup occupancy** (80 EUs), not "it's integrated so it's weak".

Consequences baked into the design:
- Minimize readback and transfers; aggregate on the GPU where it pays.
- Reuse buffers; one render target, one depth target.
- Benchmark workgroup sizes instead of assuming 256 is right (see docs/QUALITY.md).
- Use Quick Sync for encode so the render and encode can overlap in the pipeline.

## 3. Why Quick Sync

Intel's media engine encodes H.264/HEVC at 1080p far faster than real time with a fraction
of the CPU power. Verified on this machine: `h264_qsv` and `hevc_qsv` both encode
1080x1920 successfully. Software `libx264` remains the fallback for machines without QSV.

## 4. Local AI, no cloud

The product rule is that no paid/cloud AI API is used. The local stack:

- **LLM (script/research prose):** llama.cpp server with a small GGUF on Vulkan. Small
  models are good at structure and hooks, bad at facts and arithmetic - so the design
  forces numbers to come from code, and the script is reviewed at a gate.
- **TTS:** Kokoro-82M (ONNX) - small, fast on CPU, natural English; a SAPI fallback exists
  so the pipeline never dies silently.
- **Alignment:** faster-whisper word timestamps for karaoke captions.
- **Embeddings (optional):** sentence-transformers over user documents; keyword retrieval
  is the zero-download fallback.

OpenVINO is an option on Intel hardware, but it is not required: ONNX Runtime on CPU
already handles these model sizes, and the iGPU is kept busy with rendering and encoding.

## 5. Finance methodology

Backtest quality is where most finance content lies. Reelix enforces:

- **Next-open execution.** Signal on bar *i*, trade at the open of *i+1*. A test mutates all
  future bars and asserts past results are unchanged.
- **Costs.** Commission and slippage in basis points on every position change.
- **Out-of-sample.** The last 30% of history is never used for parameter choice; its return
  is reported separately.
- **Honest metrics.** CAGR, Sharpe, Sortino, max drawdown, Calmar, win rate, profit factor,
  exposure, VaR/CVaR - with drawdown always disclosed.
- **Multiple testing awareness.** Trying many strategies inflates the best Sharpe. The
  design reports in-sample and out-of-sample results side by side rather than selling the
  best in-sample number (see White's Reality Check / the deflated Sharpe ratio literature).

Known limits of the data: survivorship bias in a static file dump, some empty files, and
macro series that can be zero or negative (rates, CPI) - these are documented instead of
hidden.

## 6. Taste references

The visual language is calibrated to: Kurzgesagt (color, motion), Fireship (pacing,
typography), Apple keynote (whitespace, restraint), Veritasium (documentary pacing), and
clean data explainers (charts, numbers). The goal is "designed", not "AI generated".

## 7. Hardware and disk constraints

- 16 GB RAM shared with the iGPU: stages run sequentially; models are not loaded at once.
- `C:` has under 1 GB free: cargo home, target, venv, temp, models and output live on `D:`.
