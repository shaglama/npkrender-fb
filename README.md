# npkrender-fb

A 2D renderer for CPUs for the [npkgui](https://github.com/shaglama/npkgui) stack, in [Nitpick](https://github.com/alternative-intelligence-cp/nitpick), without C libraries. It will draw user interfaces into plain memory, for machines without a GPU, for tests, and for the moment after a GPU driver has died.

**Planned.** Nothing here can be used yet. The [execution order](https://github.com/shaglama/npkgui/blob/main/roadmap/EXECUTION-ORDER.md) shows what comes before it.

## What it will do

- Rectangles, rounded corners, shadows, glyphs, pictures, blurs and layers, in tiles that fit the cache, and only where something has changed.
- Output to Wayland and X11 shared memory, to a screen through DRM/KMS, or to a buffer in memory.
- Fixed point and SIMD without floating point: the same scene gives the same pixels everywhere.
- Compared with the GPU renderer picture by picture.

[npkrender-scene](https://github.com/shaglama/npkrender-scene) sits above it and [npkrender-gpu](https://github.com/shaglama/npkrender-gpu), and switches between them. [npkshader](https://github.com/shaglama/npkshader) makes the CPU kernels of custom shaders.

## What's here

| | |
|---|---|
| [Blueprint](research/NPKRENDER-FB-MASTER-BLUEPRINT.md) | The design, the interfaces that others rely on, the work packages and their acceptance tests |
| [Phase 0](roadmap/PHASE0-CHECKLIST.md) | Where to begin |
| `src/seed` | Small programs that pin down the riskiest arithmetic of the plan |

`scripts/verify_seed.sh` builds the seed with `npkc`, runs it at `-O0` and `-O2`, and has NIKOS check it where that is installed. It
needs Linux on x86-64 and LLVM 20.1.8.

## License

Apache-2.0. See [LICENSE](LICENSE).
