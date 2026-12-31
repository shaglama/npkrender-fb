# npkrender-fb

[![CI](https://github.com/shaglama/npkrender-fb/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/shaglama/npkrender-fb/actions/workflows/ci.yml)

Draws user interfaces with the CPU alone: rounded rectangles, shadows, gradients, text, outlines, pictures, layers and blurred backdrops, into memory, into the buffers of a window, or straight onto a
screen. It is the software renderer of the [npkgui](https://github.com/shaglama/npkgui) stack, for machines without a GPU, for tests, and for the moment after a GPU driver has died. It is written in
[Nitpick](https://github.com/alternative-intelligence-cp/nitpick) without libc, C libraries or floating point.

![Sixteen pictures drawn by npkrender-fb: a window, shadows, gradients, text, clips, blend modes, masks, a glass dialog](docs/pictures.png)

Only what has changed is drawn again, in tiles of 16 x 16 pixels. The same commands give the same pixels on every machine, bit for bit, whether a frame is drawn at once or in parts.

## What it does

| | |
| :--- | :--- |
| **Shapes** | Rectangles with a radius for each corner and a border for each side; shadows outside and inside, without a blur pass; any outline of lines and curves, by both fill rules |
| **Paints** | Colours, linear, radial (also between two circles) and conic gradients with three ways to go on |
| **Text and pictures** | From pages that the caller fills: coverage, coverage for the three stripes of a flat screen, or colours. Text is mixed in linear light |
| **Groups** | Clips by rectangles with corners or outlines, layers with opacity and 17 blend modes, masks by alpha or luminance, and layers that blur what is behind them |
| **Damage** | Up to 16 rectangles for each frame, buffers of any age, parts that scroll, commands that are hidden left out |
| **Memory** | Its own, that of somebody else, or two to three buffers in a sealed file for `wl_shm` and `MIT-SHM`, in nine formats of pixels, with dithering where there are few colours |
| **Screens** | DRM/KMS with and without atomic commits, outputs that come and go, modes, pause and resume for `logind`, framebuffers that a GPU has rendered; and the old `/dev/fb0`. The console comes back at the end |
| **A pointer** | Drawn on the way to the screen, so that moving it draws nothing else again |

It knows no window system: [npkgui](https://github.com/shaglama/npkgui) speaks Wayland and X11 and hands the buffers over. [npkrender-scene](https://github.com/shaglama/npkrender-scene) will decide
which glyph and which picture lies where in the pages, and switch between this renderer and [npkrender-gpu](https://github.com/shaglama/npkrender-gpu).

## Use

Import the one public file by relative path from a sibling checkout. This draws a card with a shadow, a gradient and a triangle:

```nitpick
use "../../npkrender-fb/src/api/npkrender_fb_api.npk".*;

fixed int64:PIXEL = 64i64;                      // coordinates have 6 fractional bits

// A card with a shadow, a gradient and a heart, into memory. The colour of the pixel at (100, 60).
func:card = uint32() never fails {
    FbCmdList:l = raw cmd_list();
    FbPrimCmd:c = NO_CMD;

    c.box = RectQ6{ x0: 0i64, y0: 0i64, x1: 200i64 * PIXEL, y1: 120i64 * PIXEL };       // the paper
    c.color = 4294375417u32;                                                            // 0xFFF6F7F9, multiplied by alpha
    drop list_push(@l.cmds, c);

    c.kind = FbPrimKind.BoxShadowLut;                                                   // the shadow
    c.box = RectQ6{ x0: 20i64 * PIXEL, y0: 20i64 * PIXEL, x1: 180i64 * PIXEL, y1: 100i64 * PIXEL };
    c.radii = CornersQ6{ top_left: 640i64, top_right: 640i64, bottom_right: 640i64, bottom_left: 640i64 };
    c.sigma = 6i64 * PIXEL;
    c.dy = 4i64 * PIXEL;
    c.color = 1342177280u32;                                                            // black, a third of it
    drop list_push(@l.cmds, c);

    uint32[1024]:ramp = [];                                                             // the card, from blue to violet
    GradientStopQ16[2]:stops = [GradientStopQ16{ offset: 0i64, color: 4281298923u32 }, GradientStopQ16{ offset: 65536i64, color: 4287519978u32 }];
    discard(raw build_gradient_ramp_1024(stops[0i64...2i64], false, ramp[0i64...1024i64]));
    int64:i = 0i64;
    while (i < 1024i64) decreases (1024i64 - i) { drop list_push(@l.ramps, ramp[i]); i = i + 1i64; }
    // t is (x - 20) / 160, with 32 fractional bits
    drop list_push(@l.gradients, FbGradient{ kind: GradientKind.Linear, extend: GradientExtend.Pad, ramp: 0i64, no_alpha: true, xx: 26843546i64, yx: 0i64, dx: -536870912i64,
                                             xy: 0i64, yy: 0i64, dy: 0i64, focal_x: 0i64, focal_r: 0i64 });
    c.kind = FbPrimKind.RRectSdf;
    c.paint = FbPaint.Gradient;
    drop list_push(@l.cmds, c);

    StripBuilder:b = raw strip_builder();                                               // a triangle
    int64[10]:path = [PATH_MOVE, 80i64 * PIXEL, 40i64 * PIXEL, PATH_LINE, 130i64 * PIXEL, 60i64 * PIXEL, PATH_LINE, 80i64 * PIXEL, 80i64 * PIXEL, PATH_CLOSE];
    StripRange:s = raw flatten_path_to_strips_q6(@b, path[0i64...10i64], false, RectPx{ x0: 0i64, y0: 0i64, x1: 200i64, y1: 120i64 }, @l);
    c = NO_CMD;
    c.kind = FbPrimKind.SparseStripSpan;
    c.from = s.from;
    c.count = s.count;
    c.box = RectQ6{ x0: s.bounds.x0 * PIXEL, y0: s.bounds.y0 * PIXEL, x1: s.bounds.x1 * PIXEL, y1: s.bounds.y1 * PIXEL };
    c.color = 4294967295u32;
    drop list_push(@l.cmds, c);

    FbRenderer:r = raw fb_renderer(DEFAULT_FB_LIMITS);                                  // keep these for all frames
    FbPages:pages = raw fb_pages(DEFAULT_FB_LIMITS);                                    // for pictures and glyphs: none here
    HeadlessTarget:t = raw fb_create_headless(200i64, 120i64, PixelFormat.Bgra8Premul, 0i64, DEFAULT_FB_LIMITS);
    DirtyRegion:d = raw dirty_region(200i64, 120i64);                                   // of the first frame everything is new, whatever this says
    FbFrame:f = raw fb_render_frame(@r, @pages, @t, @l, @d);
    if (f.err != FbError.None) { pass 0u32; }
    int64:at = 4i64 * ((60i64 * 200i64) + 100i64);
    pass (t.memory[at] => uint32) | ((t.memory[at + 1i64] => uint32) << 8u32) | ((t.memory[at + 2i64] => uint32) << 16u32) | ((t.memory[at + 3i64] => uint32) << 24u32);
};
```

Every target works with the same `fb_render_frame`. This is a screen without a window system; `picture` fills the list of commands and says what has changed:

```nitpick
func:kiosk = bool() never fails {
    DrmKmsTarget<SysKms>:t = raw fb_open_drm_kms("/dev/dri/card0", DEFAULT_DRM_OPTIONS);
    if (t.fault != DrmFault.None) { pass false; }
    FbRenderer:r = raw fb_renderer(DEFAULT_FB_LIMITS);
    FbPages:pages = raw fb_pages(DEFAULT_FB_LIMITS);
    FbCmdList:l = raw cmd_list();
    DirtyRegion:d = raw dirty_region(t.width, t.height);
    int64:n = 0i64;
    while (raw picture(n, @l, @d)) unbounded {
        FbFrame:f = raw fb_render_frame(@r, @pages, @t, @l, @d);
        if (f.err != FbError.None) { break; }
        // Wait with poll or epoll until fb_drm_event_fd(@t) can be read. A frame that came too early was not lost: what it changed is shown with the next
        while ((raw fb_drm_dispatch_events(@t)) == 0i64) unbounded { if (t.pending == 0i64) { break; } }
        drop clear_cmds(@l);
        drop clear_damage(@d);
        n = n + 1i64;
    }
    drop fb_drm_close(@t);                      // the console is there again
    pass true;
};
```

| | |
| :--- | :--- |
| Commands | `FbCmdList`, `cmd_list`, `clear_cmds`, `FbPrimCmd`, `NO_CMD`, `FbGradient`, `build_gradient_ramp_1024`, `RoundClip`, `flatten_path_to_strips_q6`, `strips_to_mask` |
| Frames | `fb_renderer`, `fb_render_frame`, `DirtyRegion`, `add_damage`, `fb_set_quality`, `fb_set_cursor`, `fb_move_cursor`, `fb_forget`, `FbCounters` in `counters` of the renderer |
| Pages | `fb_pages`, `fb_page_create`, `fb_page_write_rect`, `fb_page_destroy`. Renderers of several windows can share them |
| Memory | `fb_create_headless`, `fb_open_raw`, and your own by the trait `FbTarget` |
| Windows | `fb_create_shm_pool`, `fb_pool_fd`, `fb_pool_bytes`, `fb_pool_slot`, `fb_pool_acquire`, `fb_pool_mark_submitted`, `fb_pool_mark_released`, `fb_pool_resize`, `fb_pool_retire`, `fb_pool_close` |
| Screens | `fb_open_drm_kms`, `fb_open_drm_kms_from_fd`, `fb_drm_event_fd`, `fb_drm_dispatch_events`, `fb_drm_pause`, `fb_drm_resume`, `fb_drm_rescan_outputs`, `fb_drm_set_mode`, `fb_drm_close`, `fb_drm_scanout_formats`, `fb_drm_import_dmabuf`, `fb_drm_present_imported`, `fb_drm_remove_imported`, `fb_open_fbdev`, `fb_fbdev_close`, `fb_emergency_text_mode` |

What to know before relying on it:

- **Coordinates are whole numbers with 6 fractional bits**, y goes down, and colours are `0xAARRGGBB`, multiplied by alpha. Only the colours of text and of gradient stops are not.
- **Damage has to be complete.** A frame shows the new commands where you said that something changed, and may show the old ones everywhere else. What lies under a blur is looked after.
- **A frame that isn't shown is not lost.** `fb_render_frame` says `FlipPending`, `NoFreeSlot`, `Disconnected` or `Paused`; what it changed goes to the target with the next one.
- **A pool's slot** goes through `fb_pool_acquire`, `fb_render_frame`, your `wl_surface.commit` or `ShmPutImage`, `fb_pool_mark_submitted`, and, when the window system is done, `fb_pool_mark_released`
  with the generation that it had. After `fb_pool_resize` make new `wl_buffer` objects, destroy the old ones and call `fb_pool_retire`.
- **Under `logind`**, take the device with `TakeDevice` and open the target with `fb_open_drm_kms_from_fd`. On `PauseDevice` call `fb_drm_pause` and acknowledge it, on `ResumeDevice` `fb_drm_resume`.
  Without it a program has the screen for as long as it runs.
- **When a program dies**, the kernel puts a DRM screen in order. After `/dev/fb0` the console stays dark: call `fb_emergency_text_mode` in your `failsafe`.
- **One thread draws.** Blurred backdrops are the one thing that costs a lot; `fb_set_quality` leaves them, and shadows, out.

## What it costs

An editor with 3,800 commands on one core of a Xeon Gold 6146 from 2017, in milliseconds of processor time, the median of 200 frames:

| | 1920 x 1080 | 3840 x 2160 |
| :--- | ---: | ---: |
| A letter is typed, and the caret blinks | 0.14 | 0.35 |
| The page goes up by three lines | 2.9 | 17 |
| Everything is drawn again | 6.7 | 22 |
| For comparison: a copy of the frame | 1.3 | 8.3 |

## How it is tested

| | |
| :--- | :--- |
| Pictures | 1,200 random ones with everything there is are within 4 of 255 of a slow renderer that works by the formulas, and all but 2 of a million pixels within 2 |
| Parts | 8,400 frames that are drawn in part or scrolled, and 3,600 in buffers that come back late and in any order, are the same bytes as whole ones |
| Kernels | Blending for every pair of bytes, text within 0.54 of 255 of light that is mixed exactly, corners within 0.75, blurs within 7 of a Gaussian curve |
| Screens | A kernel in the tests takes screens away, lacks what older ones lack, and refuses every call once: no picture is ever shown in part, nothing is left behind, and the console is as it was |
| A real kernel | 70 frames on three cards of QEMU with Linux 7.0 are on the screen pixel by pixel ([tests/vm_screens.py](tests/vm_screens.py)) |
| Nonsense | 16,000 frames with any numbers in their commands end without a trap |
| Fixed sums | The sixteen pictures above, at `-O0` and `-O2` |
| Proofs | NIKOS, on nine harnesses that give any numbers to the kernels of shapes, colours, damage, blurs and formats: no fault of memory and no undefined operation |

The numbers of all of this are in the [milestones](roadmap/MILESTONES.md).

```sh
python3 tests/suite.py --references     # installs numpy for the references
scripts/ci.sh                           # every gate
```

It needs Linux on x86-64, LLVM 20.1.8, Python 3.14, `npkc`, and [npkimg](https://github.com/shaglama/npkimg) checked out next to this repository. The proofs need NIKOS; without it
`NPKRENDER_FB_ALLOW_NO_NIKOS=1` leaves them out.

| | |
| :--- | :--- |
| `src/api` | The file to import, the renderer, the painter of a tile, pages, blurs, the pointer |
| `src/contracts` | Commands, formats, and what a target has to do |
| `src/damage`, `src/kernels` | What has changed and which commands a tile needs; shapes, colours, outlines and the rows of a screen |
| `src/backends` | Memory, window buffers, DRM/KMS and fbdev |
| [Blueprint](research/NPKRENDER-FB-MASTER-BLUEPRINT.md) | The design, the interfaces that others rely on, the work packages and their acceptance tests |

## License

Apache-2.0. See [LICENSE](LICENSE).
