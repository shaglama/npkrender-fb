# npkrender-fb

A 2D renderer for CPUs for the [npkgui](https://github.com/shaglama/npkgui) stack, in [Nitpick](https://github.com/alternative-intelligence-cp/nitpick), without C libraries. It will draw user interfaces into plain memory, for machines without a GPU, for tests, and for the moment after a GPU driver has died.

**In work.** The kernels are there: damage, rectangles, shadows, gradients, text, outlines and the formats of screens. There is no renderer yet that puts them together. The [execution order](https://github.com/shaglama/npkgui/blob/main/roadmap/EXECUTION-ORDER.md) shows what is done.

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
| `src/damage` | What has changed, and which commands each tile of 16 x 16 pixels needs |
| `src/kernels` | Rectangles with corners, borders, shadows, blending, gradients, text, outlines, and rows of pixels in the format of a screen |

`scripts/ci.sh` runs every test. It needs Linux on x86-64, `npkc`, LLVM 20.1.8, Python 3.14 and NIKOS, and [npkimg](https://github.com/shaglama/npkimg) checked out next to this repository.
`python3 tests/suite.py --references` installs numpy for the references.

## License

Apache-2.0. See [LICENSE](LICENSE).
