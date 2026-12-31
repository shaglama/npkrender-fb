# What was measured

The numbers behind the gates of the [blueprint](../research/NPKRENDER-FB-MASTER-BLUEPRINT.md), section 6, on 2026-12-31. Each is asserted by the test that is named; `tests/check_npkrender_fb_plan.py`
compares the list of gates and the sums of the pictures with their sources.

| Gate | Result | Test |
| :--- | :--- | :--- |
| `AT-FB-01` | Every file compiles with `--extra-picky=no-wildx`; no C, no floating point in the library | `verify_seed.sh`, `check_npkrender_fb_plan.py`, `no_floats` in each suite |
| `AT-FB-02` | 33 descriptions of targets that don't fit are refused, among them those of the three CVEs | `wp10_scanout.py`, `wp11_buffers.py` |
| `AT-FB-03` | Nine harnesses and the seed are SAFE, without unproven checks | `wp03`, `wp06`, `wp08`, `wp10`, `wp18` |
| `AT-FB-04` | Tiles are those that the rectangles touch, for 1,500 lists of rectangles | `wp03_damage.py` |
| `AT-FB-05` | 8,400 frames in part or scrolled, and 3,649 in the buffers of 120 windows with late releases and other sizes, equal whole ones bit for bit, with and without a kept frame | `wp16_frames.py`, `wp11_buffers.py` |
| `AT-FB-06` | 2,400 scenes have just the commands in each tile that can be seen there | `wp03_damage.py` |
| `AT-FB-07` | Corners and equal borders are within 0.75 of 255 of the formula, borders with unequal sides within 1.90 | `wp06_sdf.py` |
| `AT-FB-08` | Shadows are within 0.64 of 255 of the four parts in `flt64`, and within 10.3 of the true integral | `wp06_sdf.py` |
| `AT-FB-09` | Text is within 0.54 of 255 of light that is mixed exactly | `wp08_blend.py` |
| `AT-FB-10` | 324,720 pixels are blended to the bit, four at a time and one at a time, in rows of any length and beginning | `wp08_blend.py` |
| `AT-FB-11` | 2,400 outlines are within 6.1 of 255 of their areas, and 4,300 with numbers up to 10^17 end | `wp09_strips.py` |
| `AT-FB-12` | None of 86 instructions that use the address of the target reads from it | `wp10_scanout.py` |
| `AT-FB-13`, `AT-FB-14` | 1,500 rectangles in nine formats, with rows of any pitch, have every byte where it belongs and touch no other | `wp10_scanout.py`, `wp11_buffers.py` |
| `AT-FB-15` | The file of a pool is sealed; 3,000 of them leave neither a file nor a mapping behind | `wp11_buffers.py` |
| `AT-FB-16`, `AT-FB-17` | 169 numbers of the kernel are those of its headers | `wp14_screens.py`, `wp13_fbdev.py` |
| `AT-FB-18`, `AT-FB-19` | 4,092 frames in 240 sessions, every call refused once in four kinds of kernels; and 70 frames on bochs, virtio-gpu and cirrus with Linux 7.0 | `wp14_screens.py`, `vm_screens.py` |
| `AT-FB-20` | Sixteen pictures, below | `wp20_golden.py` |
| `AT-FB-21` | Blurs are within 7 of 255 of a Gaussian curve in both ways; at 1920 x 1080 they take 9.0 MiB for a sigma just below 4 pixels, and 4 above it | `wp18_effects.py` |
| `AT-FB-22` | Typing 0.10, scrolling 2.2 and everything 5.1 times a copy of the frame, at 1920 x 1080; typing 0.04 at 3840 x 2160 | `wp24_bench.py` |

## The limits of time

Before there was any code the blueprint allowed 0.5, 2 and 8 times one `mcpy` of a frame. Two things were found out:

- `mcpy` goes byte by byte: 5.0 ms for a frame of 1920 x 1080, where a loop over words needs 1.3 ms. Everything is measured against the loop, which is the harder measure by far.
- Scrolling copies its pane twice, within the kept frame and to the target, and draws what comes into view. Two copies are therefore the least that is possible, and three are the limit.

So the limits are now 0.5, 3 and 8 times a copy by words. On a Xeon Gold 6146 from 2017, the median of 200 frames in milliseconds of processor time:

| | 1920 x 1080 | 3840 x 2160 |
| :--- | ---: | ---: |
| A copy by words | 1.3 | 8.3 |
| Typing | 0.14 | 0.35 |
| Scrolling by three lines | 2.9 | 17.1 |
| The same without `ScrollRect` | 5.6 | 18.4 |
| Everything | 6.7 | 21.6 |
| Everything, without a kept frame | 6.0 | 17.9 |

The first version needed 0.59, 10.1 and 17.6 ms for the three of them at 1920 x 1080. What helped: whole pixels instead of bytes for the target (`ScanoutDesc.words`), rows that are moved by words
instead of `mmov`, only the marked tiles in the binner, commands that are not copied, and each row of tiles going to the target while it is still in the caches.

## The sixteen pictures

`python3 tests/wp20_golden.py --pictures FOLDER` draws them. The beginning of the SHA-256 of each:

| Picture | Sum |
| :--- | :--- |
| Window | `eab3529501915fa2` |
| Shadows | `b65fce68066df7df` |
| Linear gradients | `de80a07191b3df65` |
| Circles of colour | `30e26e1979867b5b` |
| Sweeps | `7d58762ce5c9ae89` |
| Few colours | `45c2adbd85d3457c` |
| Outlines | `b0655aa1b1020596` |
| Text | `7ab692fb085f9617` |
| Text in stripes | `698fb1d930671b9f` |
| Clips | `2b4d6eb780dd96c8` |
| Blend modes | `4699680b53680a59` |
| Masks | `f67d78f59efdf92f` |
| Glass | `9cbffa2f63922353` |
| Pictures | `e293217514c68e17` |
| Typing | `63645ca7eaf1da90` |
| Scrolling | `715d9498124bd6d0` |
