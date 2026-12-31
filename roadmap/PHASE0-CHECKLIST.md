Model: Neon
Date: 2026-12-27

# `shaglama/npkrender-fb` Phase-0 Bootstrap Checklist

- **Upstream Repository**: `https://github.com/shaglama/npkrender-fb` (skeleton commit `c6fadab39cf6752284b3a33385ac08005698ba51`)
- **Ecosystem Build Tier**: `Tier 1` (Linux-only)
- **Scope**: `26` Work Packages | `11` Frozen Interface Ports | `22` Acceptance Gates

## Included Blueprints
- `research/NPKRENDER-FB-MASTER-BLUEPRINT.md`

## Phase-0 Seeds

Each seed compiles with `npkc --extra-picky=no-wildx`, links and exits `0` at `-O0` and `-O2`. A NIKOS pass covers the calls the seed's harness makes with its fixed arguments; it does not cover every input or Nitpick's own traps (`IntOverflow`, `ShiftRange`, ...). See the header of `scripts/verify_seed.sh`.

- `src/seed/npkrender_fb_seed.npk`: NIKOS `0` errors, `0` warnings (`210` checks: `176` `Ok`, `34` `Unreachable`)

## Open Requests to Nitpick

The plan works without these; each one removes a limit named in the blueprint.

- Threads, channels and `atomic<T>` are language features (`D-181`, `D-182`), but there is no pool library (`D-073`), and a thread is started and joined by the scope that owns it, so a library cannot keep workers of its own. The first release renders on the calling thread; bands are already independent, and an application's pool can run them once a slice can be lent across a spawn (`D-180` is open) (blueprint §3 item 5).
- `simd<T, N>` has no lanewise `min`/`max`, no select and no load from a slice. The blend kernel avoids them, and each kernel ships as scalar or `simd` code according to measurement (blueprint §3 item 5).
- `nbridge::Shm.memfd` is `hidden`, so `shm_create_sealed` cannot back a `wl_shm` pool. The pool makes its own sealed memfd through `nsys` (blueprint §2.3 item 5).
- `mcpy` and `mmov` go byte by byte: copying a frame of 1920 x 1080 takes `5 ms`, and a loop over words `1.3 ms`. The renderer uses the loop (milestones).
- A library cannot register cleanup for a trap (`defer` does not run, `failsafe` is the application's). `fb_emergency_text_mode` is the workaround for `fbdev` (blueprint §2.4 item 7).

## Quick Verification Command
```bash
./scripts/verify_seed.sh                  # skips NIKOS, out loud, when it is not installed
./scripts/verify_seed.sh --require-nikos  # CI and before landing
```
