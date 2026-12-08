# Quality plan and audit log

The rule is simple: **no claim without a check, no optimization without a benchmark, no
backtest without a no-look-ahead proof.**

## Gates

### Rust
```powershell
cargo fmt --all -- --check
cargo clippy --workspace --all-targets -- -D warnings
cargo test --workspace
```
(`cargo nextest` is used when installed; `cargo test` is the fallback.)

### Python
```powershell
$env:PYTHONPATH='D:\no-slop\brain'
python -m ruff check brain
python -m ty check brain            # or: python -m pyright brain
python -m pytest brain/tests -q
```

### End-to-end
```powershell
.\target\release\reelix.exe doctor
.\target\release\reelix.exe make "AAPL SMA crossover" --type finance --no-gates
```
A Short is accepted when: the MP4 is 1080x1920, 30-40 s, has an AAC audio track at -14 LUFS,
all scenes render, captions track the voice, and the finance numbers match
`finance.json`.

## Design rules

1. **iGPU first.** Vulkan/wgpu is the render path; Quick Sync is the encode path. A CPU
   fallback exists but is announced, never silent.
2. **Proof over vibes.** The backtester's future-perturbation test is mandatory. A strategy
   change that breaks it cannot merge.
3. **Honest numbers.** Fees, slippage, out-of-sample return and max drawdown are always
   shown. The LLM never does arithmetic.
4. **Determinism.** Same storyboard + seed -> same frames. Golden-frame SSIM tests guard
   the renderer.
5. **Disk discipline.** C: is never used for caches, models or builds.
6. **No secrets.** Tokens and keys live outside the repo; `.env` is git-ignored.

## Audit log

Three adversarial review rounds are run per release; findings and resolutions are
recorded here.

### Round 1 - 2026-12-07

Two independent auditors (Rust renderer, Python brain) reviewed the first working build.
They were instructed to be brutal and default to no praise.

**Fixed after round 1**

| Area | Finding | Resolution |
|---|---|---|
| Encoder | piped stderr never drained before `wait()` -> possible deadlock | stderr is drained on its own thread; content is reported on failure |
| Encoder | audio/video length mismatch aborted renders via `-shortest` | explicit `-t duration` + `apad` |
| Encoder | failed renders left a half-written `render.mp4` | writes `*.part.mp4`, renames only on success, deletes on failure |
| Encoder | software fallback produced yuv444p | `-pix_fmt yuv420p` for non-QSV codecs |
| Renderer | ~100 ms of blank frames at every scene cut | overlapping crossfade envelopes |
| Renderer | `bg.wgsl` read a different uniform layout than Rust wrote | one canonical `Globals` layout |
| Renderer | unvalidated storyboard dimensions panicked wgpu | size validation + explicit 1080x1920 guard |
| Renderer | glyph atlas could silently stop drawing text | 4096 atlas + adapter limits requested |
| Renderer | 3D bar labels stacked on the centre line | labels projected at their bar, correct side for negatives |
| Renderer | captions vanished when word timings were missing | plain-text fallback; over-wide words shrink to fit |
| Renderer | per-frame view creation, allocation, depth store | cached views, reused frame buffer, depth discarded |
| Text | kerning missing when drawing (measure-only) | kerning applied in both |
| Text | linear filtering bled glyph edges | half-texel UV inset |
| Gates | single idle browser connection could hang the gate forever | 30 s read timeout, per-connection errors ignored |
| CLI | empty topic slug wrote into `out/` itself | `short` fallback; `--type auto` now detects finance topics; `queue --out` honoured |
| Finance | "in sample" card showed the full-sample return | in-sample return derived from the equity prefix |
| Finance | empty benchmark crashed the script builder | guarded; benchmark fallback |
| Finance | unclamped CAGR exponent produced 300-digit percentages | clamped, compact formatting for huge values |
| Finance | non-positive price series were backtested as fake prices | prefix dropped instead of backfilled; macro series refused with a clear error |
| Finance | `pick_symbol` matched prose words ("cost" -> COST) | only explicit ALL-CAPS/$ tickers; SPY default |
| Finance | `excess_return` was a difference of compounded returns | annualised strategy CAGR - benchmark CAGR |
| Finance | 252-day annualisation for all asset classes | periods-per-year derived from the real date span |
| Finance | no-loss profit factor / no-downside Sortino were misleading | capped values instead of raw sums / zero |
| Finance | exposure counted non-zero returns | time held |
| Finance | `risk_free` config was ignored | threaded through the backtest |
| JSON | NaN could be serialised into the storyboard | `allow_nan=False` |

**Known and accepted for v1**

- `transition_in` is documented as a fade; other transition names are not implemented.
- Text layout is recomputed per frame (readback dominates today; caching is a future win).
- The renderer has no golden-frame tests yet; frame statistics are checked manually.
- Layout targets 1080x1920 only; other sizes are rejected with a clear error.
- The review-gate server handles one connection at a time (adequate for a local gate).
- Web research fetches pages directly; a local embedding model is optional.
- LLM-written essay/facts scripts require a running llama.cpp server; finance and
  script-file modes work without one.

### Round 2 - 2026-12-07 (fix verification)

A second auditor re-reviewed every round-1 fix and ran real end-to-end renders.

**Correct and confirmed:** encoder drain/part-file/`-t`/yuv420p; canonical uniform layouts;
dimension validation; kerning, atlas and caption fixes; bars labels; crossfade; finance
`is_return`, benchmark guard, prefix drop, word-boundary strategy detection, capped
metrics, exposure, risk-free and annualised excess return.

**Fixed after round 2**

| Finding | Resolution |
|---|---|
| Encoder hid ffmpeg's real error on write failure | `write_frame` joins the stderr thread, deletes the part file and reports ffmpeg's message |
| Half-texel UV inset blurred every glyph (wrong direction) | inset removed; glyph quads are edge-to-edge |
| "In sample" number was recomputed from downsampled equity | uses `metrics["is_return"]` |
| Strategy CAGR unclamped; huge percentages not compact | clamped at the source; `k%` / `M%` formatting |
| `risk_free` missing in the standalone finance command | wired |
| 4096 atlas not checked against the device limit | `min(device limit, 4096)` |
| `--fps 0` accepted | rejected with an error |
| Overlapping 3D scenes shared one camera (regression) | per-instance view-projection for bars |
| SRT could emit `,1000` | total milliseconds rounded once |
| Gate could stall 30 s on a speculative connection | 5 s request timeout |

**Still open (documented, not hidden):**
- The gate lists file names/sizes but not mtimes, so an old render could be approved after
  a failed re-render.
- Text-only captions (no word timings) wrap but do not shrink.
- The Rust side has only the core serde tests; the renderer has no golden-frame tests.
- One connection at a time in the gate server.

### Round 3 - 2026-12-07 (final ship review)

A third auditor verified the round-2 fixes one by one and scanned for critical risks.

- All nine named fixes **PASS** with file:line evidence (edge-to-edge glyph UVs, per-instance
  camera reaching the shader, encoder stderr surfacing, `is_return`, clamped CAGR,
  risk-free wiring, fps/kind guards, SRT rounding, 5 s gate timeout).
- Every gate green: `cargo fmt --check`, `clippy -D warnings`, `cargo test --workspace`,
  40 Python tests, `ruff`.
- Sanity scan: no secrets in the repo, no writes to `C:` or to the read-only market data,
  no panic surfaces, no data-loss paths.
- Non-blocking nits fixed afterwards: unused `image` dependency removed from
  `reelix-render`; the auto-kind heuristic now handles plurals ("strategies").
- **Verdict: shippable as a local v1.**

### Post-review hardening - 2026-12-07

Found while actually using the shipped binary on this machine (16 GB shared with the iGPU):

- `OpenBLAS error: Memory allocation still failed` when free RAM is low -> BLAS/OpenMP threads
  are capped at 2 in the Python bridge and in `scripts/env.ps1`.
- ffmpeg/Quick Sync can fail with `Cannot allocate memory` under the same pressure -> encoder
  errors now include a low-memory hint (and still surface ffmpeg's own message).
- `llama-server.exe` was not on PATH -> new `reelix llm` command starts the locally built
  server with the configured model, `-ngl 99` and `--reasoning off`.
- `examples/topics.txt` and `examples/script.md` added so the README commands run as written.
- A missing LLM server used to dump a full Python traceback -> the brain now prints one clean
  error line (`run reelix llm`) and exits 2.
- `reelix llm` warns when free RAM is below the model size and retries on the CPU with a
  2048 context if the Vulkan load fails (low shared memory).

### Polish pass - 2026-12-07

- Audio-reactive visuals: the music's beat times are written into the storyboard and the
  renderer pulses its glows on each beat.
- Procedural sound design (`sound_design.py`): impact, whooshes at scene starts and soft
  ticks, mixed under the voice - no downloaded assets.
- Scene transitions vary (`fade` / `slide_up`) instead of every cut looking the same.
- Caption highlight grows into the word instead of snapping.
- Fonts: open-license display/bold/regular/mono set in `assets/fonts` (see FONTS.md).
- New tests: `test_contract.py` (17), `test_sound_design.py` (5) and the GPU frame smoke
  test (`frame_smoke.rs`: frame size, visible ink, determinism).
- Polish audit (round 4) fixes: SFX ticks now land on the music's accented downbeat, the
  caption highlight expands around the word, the GPU smoke test loads the bundled fonts
  and fails instead of skipping on non-adapter errors, font fallbacks are announced,
  `beat_pulse` uses binary search, and tests pin the transition mapping and the `beats`
  default for older storyboards.

### V2 - parallel quality pass (9 streams) - 2026-12-08

Nine non-overlapping agents worked on disjoint files: palette + editorial scenes, a
post-processing pass (bloom, chromatic aberration, vignette, grain), typography/easing,
facts sheet, LLM narration with a number validator, beat-snapped pacing, audio polish,
research retrieval (BM25 + citations), and end-to-end/contract tests.

Integrated and verified on this machine:
- Rust builds clean; `clippy -D warnings` clean; workspace tests pass, including the GPU
  frame test.
- Python: 148 fast tests pass; `ruff`, `ty` and `pyright` all clean.
- New runtime path: facts -> LLM narration (numbers locked) -> template fallback ->
  code-filled visual payloads -> TTS -> polished voice -> beat-snapped scenes -> render.
- One integration bug found by running it: the post pass sampled the scene texture without
  `TEXTURE_BINDING`; fixed in `renderer.rs`.




