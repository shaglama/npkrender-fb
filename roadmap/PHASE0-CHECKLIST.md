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

## Quick Verification Command
```bash
./scripts/verify_seed.sh                  # skips NIKOS, out loud, when it is not installed
./scripts/verify_seed.sh --require-nikos  # CI and before landing
```
