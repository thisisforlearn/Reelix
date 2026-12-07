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

### Round 1
- Rust renderer audit: see `docs/audit-round1-rust.md` summary in the log below.
- Python brain audit: see `docs/audit-round1-python.md` summary in the log below.

_(filled in as the audits report; each finding gets fixed and re-tested)_
