#!/usr/bin/env bash
# scripts/ci.sh [--part K/N]
#
# Every gate of npkrender-fb: the Phase-0 seed, the proof gate, and one suite for each work package. What a suite checks is
# written at its top. --part 2/4 runs every fourth step, beginning with the second: several machines share the work.
#
# npkimg has to be checked out next to this repository. NIKOS is needed too: where it is not installed, as on hosted runners,
# NPKRENDER_FB_ALLOW_NO_NIKOS=1 leaves the proofs out and says so; everything else runs.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

part=1 parts=1
if (( $# > 0 )); then
    [[ $# == 2 && "$1" == --part && "$2" =~ ^([1-9])/([1-9])$ ]] && (( BASH_REMATCH[1] <= BASH_REMATCH[2] )) || {
        echo "usage: scripts/ci.sh [--part K/N]" >&2
        exit 2
    }
    part="${BASH_REMATCH[1]}" parts="${BASH_REMATCH[2]}"
fi

for sibling in npkimg; do
    [[ -d "../$sibling/src/color" ]] || {
        echo "[ci] FAIL: ../$sibling is missing: git clone https://github.com/shaglama/$sibling next to this repository" >&2
        exit 1
    }
done

has_nikos=0
if command -v "${IKOS_PP:-ikos-pp}" >/dev/null 2>&1 && command -v "${IKOS_ANALYZER:-ikos-analyzer}" >/dev/null 2>&1; then
    has_nikos=1
elif [[ "${NPKRENDER_FB_ALLOW_NO_NIKOS:-0}" != "1" ]]; then
    echo "[ci] FAIL: ikos-pp / ikos-analyzer not found (set NPKRENDER_FB_ALLOW_NO_NIKOS=1 to do without the proofs)" >&2
    exit 1
fi

count=0 ran=0
step() { # label, command...
    count=$((count + 1))
    (( (count - 1) % parts == part - 1 )) || return 0
    echo "=== [$count] $1 ==="
    shift
    "$@"
    ran=$((ran + 1))
}

if (( has_nikos )); then
    step "Phase-0 seed (AT-FB-01, AT-FB-03)" bash scripts/verify_seed.sh --require-nikos
    step "the proof gate finds planted faults" python3 -B tests/nikos_gate.py
else
    step "Phase-0 seed (AT-FB-01), without NIKOS" bash scripts/verify_seed.sh
fi
step "the blueprint and the code agree" python3 -B tests/check_npkrender_fb_plan.py
step "WP-03 to WP-05 damage, buffers of any age, and the commands of each tile (AT-FB-02, 04 to 06)" python3 -B tests/wp03_damage.py
step "WP-06, WP-07 rectangles with corners, borders and shadows (AT-FB-07, 08)" python3 -B tests/wp06_sdf.py
step "WP-08 blending, text in linear light, blend modes and gradients (AT-FB-09, 10)" python3 -B tests/wp08_blend.py
step "WP-09 outlines as coverage (AT-FB-11)" python3 -B tests/wp09_strips.py
step "WP-10 the formats of screens and windows (AT-FB-12 to 14)" python3 -B tests/wp10_scanout.py
step "WP-11, WP-12 the buffers of a window, and memory of others (AT-FB-02, 05, 14, 15)" python3 -B tests/wp11_buffers.py
step "WP-13 the old frame buffer (AT-FB-16, 19)" python3 -B tests/wp13_fbdev.py
step "WP-14, WP-15, WP-21, WP-22 screens through DRM/KMS (AT-FB-17 to 19)" python3 -B tests/wp14_screens.py
step "WP-16, WP-17, WP-23 whole frames, in parts and scrolled, next to the formulas (AT-FB-05, 20)" python3 -B tests/wp16_frames.py
step "WP-18, WP-19 blurred backdrops and a pointer (AT-FB-21)" python3 -B tests/wp18_effects.py
step "WP-20 sixteen pictures that stay as they are (AT-FB-20)" python3 -B tests/wp20_golden.py
step "WP-24 what frames cost (AT-FB-22)" python3 -B tests/wp24_bench.py
step "WP-26 the README" python3 -B tests/wp26_readme.py
step "screens on a real kernel, where there is one to be read" python3 -B tests/vm_screens.py

echo "[ci] $ran of $count steps passed (part $part/$parts)$( (( has_nikos )) || echo ', without the proofs')"
