Model: Neon
Date: 2026-12-27
Project: `npkrender-fb` (Zero-C Framebuffer, DRM/KMS, Shared-Memory & SIMD Tile 2D Rendering Library in Nitpick)
Target Repository: `https://github.com/shaglama/npkrender-fb` (initial commit `c6fadab39cf6752284b3a33385ac08005698ba51`, `Apache-2.0`)
Companion Repositories: `npkrender-gpu` (the GPU twin of this library), `npkvulkan` (`8c9b515`), `npkrender-scene` (`c3dab1e`, the scene layer over both renderers), `npkgui` (`80aed38`), `npkimg` (`91ed846`), `npktext-shape` (`c7bd6c3`)
Mandate: `safety > correctness > performance > all else` (`100% --extra-picky=no-wildx`, zero C code, zero external driver processes, zero-float deterministic `Q26.6`/`Q16.16` SIMD tile-binned 2D compositor, LP64-verified Linux DRM/KMS & `fbdev` `ioctl` ABIs, Z3/`npkprove` + NIKOS `SAFE`)

# `npkrender-fb` Master Architecture & Parallel Implementation Blueprint

## 1. Executive Mandate & Dual Architectural Role

**`shaglama/npkrender-fb`** (`NPKRender-FB Frame Buffer Rendering Library in Nitpick`, initial commit `c6fadab39cf6752284b3a33385ac08005698ba51`, `Apache-2.0`) is Nitpick's **100% pure, in-process, zero-C, zero-libc, zero-float framebuffer and software 2D rendering engine**.

In the Nitpick GUI and systems stack, `npkrender-fb` serves **two equally critical missions**:

1. **Direct Scanout & Window Shared-Memory Renderer (Kiosks, Embedded, Servers, Consoles, VMs & Lightweight Desktops)**: Renders rich 60–120 Hz user interfaces directly onto:
   - **Linux DRM/KMS (`/dev/dri/cardN`)** dumb-buffer + legacy/atomic VSync page-flipped displays (`simpledrm`, `amdgpu`, `i915`/`xe`, `nouveau`/`nova`, `vc4` Raspberry Pi, `rockchip`, `virtio-gpu`, USB/SPI displays).
   - **Linux Framebuffer (`/dev/fb0` `fbdev`)** packed-pixel hardware & early-boot consoles.
   - **Wayland `wl_shm` & X11 `MIT-SHM`** sealed `memfd_create` shared-memory window buffers (no GPU needed under WSLg, in containers or in headless VMs). The toolkit owns the Wayland or X11 connection and this library owns only the pool (§2.5). `MIT-SHM` descriptor passing needs a local socket, so over SSH or TCP the toolkit sends the damaged rows with core `PutImage` instead.
   - **Raw Linear Scanout Surfaces** (UEFI `EFI_GRAPHICS_OUTPUT_PROTOCOL` GOP framebuffers, bare-metal/RTOS slices, and deterministic headless CI golden-frame buffers). The first release tests this target on Linux only; a UEFI or bare-metal build of Nitpick itself is outside this plan.
2. **Indestructible `D-149` Live Failover Backend for `npkrender-scene`**: Because `npkvulkan` isolates vendor C/C++ GPU drivers out-of-process (`D-149`) and Chromium deprecated SwiftShader JIT fallback due to JIT memory-corruption attack surface ([Chromium SwiftShader Docs](https://chromium.googlesource.com/chromium/src/+/main/docs/gpu/swiftshader.md)), `npkrender-fb` provides a **zero-JIT, AOT-verified `--extra-picky=no-wildx` SIMD software engine**. If a user's Vulkan driver segfaults (`EDriverFault`) or hangs (`EDriverDeadline`), `npkrender-scene` switches to `npkrender-fb`: at once after a crash, and when the call's deadline expires after a hang (`npkvulkan` §4.1). `npkrender-scene` keeps the scene, so no state is lost, and the output is near-pixel-identical.

---

## 2. Complete LP64-Verified Linux Kernel `ioctl` & Scanout ABI Specification

Every struct byte size, field offset, and 32-bit `ioctl` command constant below was **verified directly against Linux kernel UAPI headers (`<linux/fb.h>`, `<drm/drm.h>`, `<drm/drm_mode.h>`, `<drm/drm_fourcc.h>`) via C `sizeof`/`offsetof` compilation on x86_64 LP64** (identical on `aarch64` and `riscv64` LP64).

### 2.1 Linux DRM/KMS (`/dev/dri/cardN`) Exact `ioctl` Table (`base = 'd' = 0x64`)

Formula: `_IOC(dir, 0x64, nr, size) = (dir << 30) | (size << 16) | (0x64 << 8) | nr` (`_IO: dir=0`, `_IOW: dir=1`, `_IOR: dir=2`, `_IOWR: dir=3`).

| DRM `ioctl` Symbol | `nr` | Direction | LP64 Struct Size | Exact Request Hex | Nitpick `int64` Decimal | Core Usage in `npkrender-fb` |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| `DRM_IOCTL_GEM_CLOSE` | `0x09` | `_IOW` | `8` B | `0x40086409` | `1074291721` | Drop the GEM handle that `PRIME_FD_TO_HANDLE` returned, once `ADDFB2` holds its own reference (external `DMA-BUF` scanout, §2.4 item 8). |
| `DRM_IOCTL_GET_CAP` | `0x0C` | `_IOWR` | `16` B | `0xC010640C` | `3222299660` | Check `DRM_CAP_DUMB_BUFFER` (`0x1`), `DUMB_PREFERRED_DEPTH` (`0x3`), `DUMB_PREFER_SHADOW` (`0x4`), `TIMESTAMP_MONOTONIC` (`0x6`), `ADDFB2_MODIFIERS` (`0x10`), `CRTC_IN_VBLANK_EVENT` (`0x12`). |
| `DRM_IOCTL_SET_CLIENT_CAP` | `0x0D` | `_IOW` | `16` B | `0x4010640D` | `1074816013` | Enable `DRM_CLIENT_CAP_UNIVERSAL_PLANES` (`2`) & `DRM_CLIENT_CAP_ATOMIC` (`3`). |
| `DRM_IOCTL_SET_MASTER` | `0x1E` | `_IO` | `0` B | `0x0000641E` | `25630` | Acquire KMS master on VT focus (when not opened via `logind` `TakeDevice`). |
| `DRM_IOCTL_DROP_MASTER` | `0x1F` | `_IO` | `0` B | `0x0000641F` | `25631` | Release KMS master on exit when the descriptor was opened directly. Under `logind` the session daemon drops and restores master itself (§2.4 item 6). |
| `DRM_IOCTL_PRIME_HANDLE_TO_FD` | `0x2D` | `_IOWR` | `12` B | `0xC00C642D` | `3222037549` | Export GEM dumb handle as `DMA-BUF` fd (`DRM_CLOEXEC`). |
| `DRM_IOCTL_PRIME_FD_TO_HANDLE` | `0x2E` | `_IOWR` | `12` B | `0xC00C642E` | `3222037550` | Import external `DMA-BUF` fd onto KMS scanout plane. |
| `DRM_IOCTL_MODE_GETRESOURCES` | `0xA0` | `_IOWR` | `64` B | `0xC04064A0` | `3225445536` | Two-call pattern (`count_*` query -> pointer-array fill) for connectors, encoders, CRTCs. |
| `DRM_IOCTL_MODE_GETCRTC` | `0xA1` | `_IOWR` | `104` B | `0xC06864A1` | `3228066977` | Save original boot/TTY CRTC state & `drm_mode_modeinfo` (`68` B) for clean exit restore! |
| `DRM_IOCTL_MODE_SETCRTC` | `0xA2` | `_IOWR` | `104` B | `0xC06864A2` | `3228066978` | Legacy initial modeset & TTY restore on shutdown and on error returns (§2.4 item 7 says what happens on a trap). |
| `DRM_IOCTL_MODE_GETENCODER` | `0xA6` | `_IOWR` | `20` B | `0xC01464A6` | `3222561958` | Map connector `encoder_id` -> `crtc_id` & `possible_crtcs` mask. |
| `DRM_IOCTL_MODE_GETCONNECTOR` | `0xA7` | `_IOWR` | `80` B | `0xC05064A7` | `3226494119` | Enumerate `CONNECTED` (`1`) outputs, physical `mm_width`/`mm_height`, & preferred `DRM_MODE_TYPE_PREFERRED` (`1<<3`) mode. |
| `DRM_IOCTL_MODE_GETPROPERTY` | `0xAA` | `_IOWR` | `64` B | `0xC04064AA` | `3225445546` | Resolve atomic property names (`"FB_ID"`, `"CRTC_ID"`, `"ACTIVE"`, `"MODE_ID"`, `"FB_DAMAGE_CLIPS"`). |
| `DRM_IOCTL_MODE_GETPROPBLOB` | `0xAC` | `_IOWR` | `16` B | `0xC01064AC` | `3222299820` | Read EDID & `IN_FORMATS` modifier blobs. |
| `DRM_IOCTL_MODE_RMFB` | `0xAF` | `_IOWR` | `4` B | `0xC00464AF` | `3221513391` | Legacy framebuffer teardown (prefer `CLOSEFB` when available to avoid blanking active CRTC). |
| `DRM_IOCTL_MODE_PAGE_FLIP` | `0xB0` | `_IOWR` | `24` B | `0xC01864B0` | `3222824112` | Legacy tear-free VSync page flip (`DRM_MODE_PAGE_FLIP_EVENT = 0x01`). |
| `DRM_IOCTL_MODE_DIRTYFB` | `0xB1` | `_IOWR` | `24` B | `0xC01864B1` | `3222824113` | Flush dirty clip rects (`drm_clip_rect` `u16 x1,y1,x2,y2`) on `simpledrm`, `virtio-gpu`, `bochs`, `evdi`, USB/SPI panels! |
| `DRM_IOCTL_MODE_CREATE_DUMB` | `0xB2` | `_IOWR` | `32` B | `0xC02064B2` | `3223348402` | Allocate double/triple scanout dumb buffers (`height, width, bpp=32, flags=0 -> handle, pitch, size`). |
| `DRM_IOCTL_MODE_MAP_DUMB` | `0xB3` | `_IOWR` | `16` B | `0xC01064B3` | `3222299827` | Obtain fake `mmap` `offset` on the DRM fd (`MAP_SHARED`, `PROT_READ \| PROT_WRITE`). |
| `DRM_IOCTL_MODE_DESTROY_DUMB` | `0xB4` | `_IOWR` | `4` B | `0xC00464B4` | `3221513396` | Release GEM dumb buffer handle after `munmap` and `CLOSEFB`/`RMFB`. |
| `DRM_IOCTL_MODE_GETPLANERESOURCES` | `0xB5` | `_IOWR` | `16` B | `0xC01064B5` | `3222299829` | List universal primary, overlay, and cursor planes. |
| `DRM_IOCTL_MODE_GETPLANE` | `0xB6` | `_IOWR` | `32` B | `0xC02064B6` | `3223348406` | Inspect supported FourCC pixel formats per plane. |
| `DRM_IOCTL_MODE_ADDFB2` | `0xB8` | `_IOWR` | `104` B | `0xC06864B8` | `3228067000` | Register dumb buffer with explicit FourCC (`XRGB8888 = 0x34325258`, `ARGB8888 = 0x34325241`, `RGB565 = 0x36314752`). Note 4-byte LP64 pad before `u64 modifier[4]` at offset `72`! |
| `DRM_IOCTL_MODE_OBJ_GETPROPERTIES` | `0xB9` | `_IOWR` | `32` B | `0xC02064B9` | `3223348409` | Query property IDs/values on connector (`0xc0c0c0c0`), CRTC (`0xcccccccc`), and plane (`0xeeeeeeee`). |
| `DRM_IOCTL_MODE_ATOMIC` | `0xBC` | `_IOWR` | `56` B | `0xC03864BC` | `3224921276` | Atomic `TEST_ONLY` (`0x0100`) validation, a first commit with `ALLOW_MODESET` (`0x0400`), then `NONBLOCK \| PAGE_FLIP_EVENT` (`0x0201`) tear-free commits with `FB_DAMAGE_CLIPS`. |
| `DRM_IOCTL_MODE_CREATEPROPBLOB` | `0xBD` | `_IOWR` | `16` B | `0xC01064BD` | `3222299837` | Upload `drm_mode_modeinfo` (`68` B) & `drm_mode_rect[]` (`16` B each) `FB_DAMAGE_CLIPS` blobs. |
| `DRM_IOCTL_MODE_DESTROYPROPBLOB` | `0xBE` | `_IOWR` | `4` B | `0xC00464BE` | `3221513406` | Free previous frame's `FB_DAMAGE_CLIPS` blob ID. |
| `DRM_IOCTL_MODE_CLOSEFB` | `0xD0` | `_IOWR` | `8` B | `0xC00864D0` | `3221775568` | Close FB handle without disabling active CRTC scanout (Linux 6.8+, fallback to `RMFB`). |

- **Critical `DRM_CAP_DUMB_PREFER_SHADOW` Rule**: Dumb buffers are frequently mapped Write-Combining (`WC`) over PCIe BARs or uncached RAM—reading *from* a dumb buffer during alpha blending (`dst` read in `SrcOver`) runs **`20x–100x` slower** than cached RAM! `npkrender-fb` ALWAYS composites dirty tiles inside an aligned, L1/L2-cache-hot Nitpick `Bgra8Premul` shadow/tile buffer and performs a **write-only sequential SIMD streaming blit** (with format conversion/dithering) of only the damaged tile spans into the mapped dumb buffer!
- **Non-Blocking VSync Event Read**: Page-flip completion arrives on the DRM fd (`epoll`-monitored) as a `32`-byte `struct drm_event_vblank` (`u32 type = DRM_EVENT_FLIP_COMPLETE = 0x02, u32 length = 32, u64 user_data, u32 tv_sec, u32 tv_usec, u32 sequence, u32 crtc_id`). One `read` returns whole events only, possibly several: the reader uses a buffer of at least `1,024` bytes, walks it by the `length` of each `8`-byte `struct drm_event` header (`u32 type, u32 length`), rejects a `length` below `8` or past the bytes read, and skips types it does not know.

### 2.2 Legacy Linux `fbdev` (`/dev/fb0`) Exact LP64 Layout

Verified directly against `/usr/include/linux/fb.h`:
- `FBIOGET_VSCREENINFO = 0x00004600` (`17920`), `FBIOPUT_VSCREENINFO = 0x00004601` (`17921`), `sizeof(struct fb_var_screeninfo) = 160` bytes:
  - `xres` (`u32` @ `0`), `yres` (`u32` @ `4`), `xres_virtual` (`u32` @ `8`), `yres_virtual` (`u32` @ `12`), `xoffset` (`u32` @ `16`), `yoffset` (`u32` @ `20`), `bits_per_pixel` (`u32` @ `24`), `grayscale` (`u32` @ `28`), `red` `fb_bitfield` (`{u32 offset, length, msb_right}` @ `32`), `green` (`@ 44`), `blue` (`@ 56`), `transp` (`@ 68`).
- `FBIOGET_FSCREENINFO = 0x00004602` (`17922`), `sizeof(struct fb_fix_screeninfo) = 80` bytes:
  - `id[16]` (`@ 0`), `smem_start` (`u64` @ `16`), `smem_len` (`u32` @ `24`), `type` (`u32` @ `28`, require `FB_TYPE_PACKED_PIXELS == 0`), `visual` (`u32` @ `36`, require `FB_VISUAL_TRUECOLOR == 2` or `DIRECTCOLOR == 4`), `line_length` (`u32` @ `48` — **mandatory byte stride**!).
- `FBIOPAN_DISPLAY = 0x00004606` (`17926`, hardware double-buffering when `yres_virtual >= 2 * yres`), `FBIO_WAITFORVSYNC = 0x40044620` (`1074021920`).

### 2.3 Five Framebuffer & Shared-Memory CVEs Defeated by Construction

1. **`CVE-2026-143606` (kernel `vfb` driver: a huge `FBIOPUT_VSCREENINFO` virtual width overflows the `int` line-length multiplication -> `fbcon` OOB write, Dec 2026)** ([OX.Radar](https://www.ox.security/ox-radar/cve/CVE-2026-143606/)): The driver itself needs the kernel fix; the same overflow cannot happen in `npkrender-fb`, because `validate_scanout_geometry` computes `min_row_bytes = width_px * bpp_bytes` and `((height_px - 1) * pitch_bytes) + min_row_bytes <= map_bytes - base_off` strictly in checked 64-bit `int64` arithmetic (`1 <= width, height <= 32,768`, `pitch_bytes <= 262,144`) before touching a single pixel.
2. **`CVE-2014-9766` (`pixman` `stride * height` 32-bit allocation wrap, CVSS 9.8)** ([NVD](https://nvd.nist.gov/vuln/detail/CVE-2014-9766)): Every headless/shadow surface allocation rejects `stride * height > FbLimits.max_surface_bytes` (`256 MiB` default) in 64-bit checked arithmetic.
3. **`CVE-2022-44638` (`pixman` trapezoid edge fixed-point overflow -> heap OOB write)**: All incoming `Q26.6` coordinates are clamped to `[-16,777,216, +16,777,216]` (`±262,144 px`) at primitive ingestion before any edge-delta or SDF distance math runs.
4. **`CVE-2008-1379` (X11 `MIT-SHM` `fbShmPutImage` OOB read)** ([Rapid7](https://www.rapid7.com/db/vulnerabilities/cve-2008-1379/)): Shared-memory pool sub-buffers verify `pool_offset >= 0`, `pool_offset % 64 == 0`, and `pool_offset + (height * pitch) <= sealed_shm_size`.
5. **Wayland `wl_shm` `ftruncate` `SIGBUS` Crash** ([wlroots #2399](https://github.com/swaywm/wlroots/issues/2399)): `npkrender-fb` creates every Wayland `wl_shm` and X11 `MIT-SHM` backing pool as its own sealed memfd: `memfd_create` (`MFD_CLOEXEC | MFD_ALLOW_SEALING`), `ftruncate`, then `fcntl(F_ADD_SEALS, F_SEAL_SHRINK | F_SEAL_GROW | F_SEAL_SEAL)` applied before `mmap`, all through `nsys`. Truncation under the compositor's mapping is then impossible at the kernel VFS layer. `nbridge::shm_create_sealed` cannot be used here: its `Shm.memfd` field is `hidden`, so the descriptor could never be handed to the toolkit for `wl_shm.create_pool` or `ShmAttachFd`. `F_SEAL_WRITE` is not set, because this process writes the pixels.

### 2.4 KMS Bring-Up, Events, Hotplug, Session Switching and Teardown (`PORT-FB-10`)

1. **Choosing connector, CRTC and plane.** After `SET_CLIENT_CAP` for `UNIVERSAL_PLANES` and `ATOMIC`: take the connector the caller named, else the first with `connection == 1` and at least one mode; take the caller's mode, else the one flagged `DRM_MODE_TYPE_PREFERRED`, else the first. Take the CRTC the connector's current encoder already drives, else the lowest CRTC index `i` whose bit is set in the `possible_crtcs` of one of the connector's encoders and that no other connected connector is using. Take the plane whose `possible_crtcs` has bit `i` and whose `type` property is `1` (`Primary`; `0` is `Overlay`, `2` is `Cursor`). Property ids are looked up by name once (`OBJ_GETPROPERTIES`, then `GETPROPERTY` per id): connector `CRTC_ID`; CRTC `MODE_ID` and `ACTIVE`; plane `type`, `FB_ID`, `CRTC_ID`, `SRC_X`, `SRC_Y`, `SRC_W`, `SRC_H` (`16.16` fixed point), `CRTC_X`, `CRTC_Y`, `CRTC_W`, `CRTC_H`, and, where present, `FB_DAMAGE_CLIPS` and `IN_FORMATS`. A missing required property selects the legacy path.
2. **First commit and later commits.** The first commit sets all of the above with the mode as a `68`-byte blob, first as `TEST_ONLY | ALLOW_MODESET` (`0x0500`) and, if that passes, blocking with `ALLOW_MODESET` (`0x0400`). Without `ALLOW_MODESET` the kernel refuses a commit that changes the mode. Later commits change only `FB_ID` (and `FB_DAMAGE_CLIPS`) with `NONBLOCK | PAGE_FLIP_EVENT`. One commit may be outstanding per CRTC; a second before the flip event fails `EBUSY`, so `fb_render_frame` answers `FlipPending` without calling the kernel, keeps the damage it was given for the next frame, and the host draws again when `fb_drm_dispatch_events` reports the flip.
3. **Dumb buffers.** `DRM_CAP_DUMB_BUFFER` is required. Buffers are `32` bpp `XRGB8888`; the kernel's `pitch` and `size` are used as returned and pass `validate_scanout_geometry` before the first write. Two buffers are enough: composition happens in the retained shadow frame (§3 item 4), and only the copy into the back buffer waits for a free buffer.
4. **Damage.** `FB_DAMAGE_CLIPS` is an array of `drm_mode_rect` (`int32 x1, y1, x2, y2`, `16` B) in framebuffer coordinates, of which this library sends at most `16`. It describes what changed since the frame shown before, not the buffer-age union the copy used. It is a hint: the whole buffer must be correct. The blob is destroyed after the commit that used it.
5. **Hotplug.** This library opens no netlink socket. The KMS host learns of a `drm` change uevent (or polls on a timer) and calls `fb_drm_rescan_outputs`, which re-reads the connector and answers `Unchanged`, `ModesChanged`, `Disconnected` or `Connected`. `GETCONNECTOR` with `count_modes == 0` makes the kernel probe the display, which can take tens of milliseconds, so a rescan runs only when asked. While disconnected the target renders into the shadow and commits nothing; on `Connected` or `ModesChanged` the host picks a mode and the next present is a first commit again, with every buffer at age `0`.
6. **Session switching.** Under `logind` the host gets `PauseDevice` and calls `fb_drm_pause`: the target stops committing and forgets a pending flip, and the host then acknowledges with `PauseDeviceComplete`. On `ResumeDevice` the host calls `fb_drm_resume`. `logind` keeps a DRM device open across the pause and only toggles master, so the descriptor delivered with `ResumeDevice` is a duplicate of the one the target holds: the target keeps its own and the host closes the duplicate. Another session has programmed the CRTC meanwhile, so the next present is a first commit (`ALLOW_MODESET`) with every buffer at age `0`. Without `logind`, a descriptor opened directly works for a kiosk that never switches VT; switching through `VT_SETMODE` with `VT_PROCESS` needs signals delivered through `signalfd` and is deferred.
7. **Teardown, and what a trap leaves behind.** `fb_drm_close`, `fb_fbdev_close` and every error return restore the saved CRTC (or `fb_var_screeninfo`), free framebuffers and dumb buffers, and drop master if this process took it. On a trap or a kill none of that code runs: `defer` does not run on a trap, and `failsafe` belongs to the application, not to a library. For DRM the kernel cleans up when the last descriptor closes (framebuffers and dumb buffers are freed, and the fbdev console emulation is restored where it exists), and `logind` releases the session's device. `fbdev` has no such net: a process that dies with the console in `KD_GRAPHICS` leaves it blank. `fb_emergency_text_mode()` is for the application's own `failsafe`: it allocates nothing and keeps no state, opens `/dev/tty` (else `/dev/tty0`), issues `KDSETMODE` (`0x4B3A`) with `KD_TEXT` (`0`), and ignores every error.
8. **Scanning out a buffer rendered elsewhere.** `fb_drm_scanout_formats` returns the primary plane's formats and, from `IN_FORMATS`, its modifiers, for `npkrender-gpu`'s `GpuDmaBufConstraints` (which it passes to `npkvulkan`). `fb_drm_import_dmabuf` turns one exported image into a framebuffer once (`PRIME_FD_TO_HANDLE`, `ADDFB2` with `DRM_MODE_FB_MODIFIERS` and the modifier in every used plane slot, then `GEM_CLOSE` on the handle), and `fb_drm_present_imported` flips to it through the same commit and event code as the dumb-buffer path. This needs `DRM_CAP_ADDFB2_MODIFIERS`, or a `LINEAR` image without it.
9. **Testing without a display.** Every kernel call of the screens goes through the trait `KmsIo` of `src/backends/kms_io.npk` (`ioctl`, `map`, `unmap`, `events`, `number`, `hang_up`) with two implementations: `sys()` calls, and a kernel in the test (`tests/kms_mock.npk`) that has connectors, planes, properties, framebuffers, blobs and events, can lack what older kernels lack, refuses any call on request, and counts every rule that a program breaks. An address can't be read as a number in Nitpick, and the structures of these calls are full of them, so all structures lie on one mapped piece of memory, whose address `mmap` gives as a number. Errors have no numbers either: any refusal of a flip means that the screen is somebody else's or gone, and the next frame sets everything again. `AT-FB-16..19` run against that kernel in CI. `tests/vm_screens.py` does the same with a real one: a virtual machine whose only program is a Nitpick one draws on three cards of QEMU, and pictures of its screen are compared pixel by pixel. It says that it is skipped where QEMU or a readable kernel is missing.

### 2.5 Window Buffer Pools: What the Toolkit Owns and What This Library Owns (`PORT-FB-09`)

`npkrender-fb` speaks no window-system protocol. `SealedShmSwapPool` owns one sealed memfd, its mapping, and the state of each slot; the toolkit (`npkgui` `PORT-TK-03`) owns the connection and every protocol object.

1. **What the toolkit reads from the pool.** The descriptor (borrowed: the toolkit sends it and does not close it), the pool size, and per slot `offset`, `width`, `height`, `stride` and a `generation` that changes whenever the slot's geometry changes. From these it creates the `wl_shm_pool` and one `wl_buffer` per slot, or attaches the segment with `ShmAttachFd` (`MIT-SHM` `1.2`, local socket only).
2. **Frame protocol.** `fb_pool_acquire` returns a slot that is not busy together with its age, or `NoFreeSlot` (the frame is skipped, not blocked); until that slot is submitted it returns the same one. The renderer draws into it. The toolkit attaches or puts the slot, reports this frame's damage, and calls `fb_pool_mark_submitted`. `fb_pool_mark_released` is called on `wl_buffer.release` or on the `ShmCompletion` event, with the `generation` that the slot had when it was submitted: after a resize a release may belong to the memory of the pool before. A slot's age is `0` when new or resized, otherwise the number of frames since it was last drawn, as in `EGL_EXT_buffer_age`.
3. **Slot counts.** Wayland: two slots, and a third when both are busy; never more than `3`. X11: the server copies the pixels, so one slot is enough when the host waits for `ShmCompletion` before the next frame, and two avoid the wait.
4. **Resize.** Each slot has a capacity. A new size that fits is a new `generation` in the same pool, for which the toolkit creates new `wl_buffer` objects; a slot that the window system still reads stays busy. A size that does not fit makes a new pool whose slots hold `1.5` times the bytes asked for (bounded by `FbLimits.max_surface_bytes`), so that an interactive resize does not create a pool per frame. `fb_pool_resize` says which of both it was. The old pool is unmapped and closed when its last busy slot is released and the toolkit has destroyed its objects (`fb_pool_retire`). The file always has room for three slots: pages that nobody writes to take no memory, and its seals let nothing grow.
5. **Remote X11.** Without descriptor passing the pool is still the render target, and the toolkit sends the damaged rows from the slot with core `PutImage`. That choice is the toolkit's; nothing in this library changes.

---

## 3. High-Speed `16x16` Tile-Binned & `4xN` Sparse-Strip SIMD Software Compositor

Drawing directly on **Linebender `vello_cpu` (`0.5.0`, Dec 2026)** ([vello_cpu](https://lib.rs/crates/vello_cpu)) and **Zed `gpui` Nov 2026** analytical primitive optimizations ([Zed Nov 2026](https://zed.dev/blog/this-month-in-gpui-2026-11)):

1. **`buffer_age` (`1..3`) Multi-Rect Damage Ring (`DirtyRegion`, 16 Disjoint Rects + `64`-Macro-Tile Bitmask)**:
   - Avoids the bottleneck of a small fixed rectangle count (Slint's software renderer keeps at most `3`; the issue number `Slint #14954` cited here earlier could not be verified and nothing depends on it): `DirtyRegion` tracks up to **`16` disjoint integer `RectPx` clips** plus an `8x8` viewport macro-tile bitmask (`uint64`).
   - On double-buffered (`buffer_age == 2`) or triple-buffered (`buffer_age == 3`) DRM/Wayland swapchains, `union_damage_by_buffer_age` unions the last `buffer_age` frames' damage so inactive backbuffers never show stale cursor/typing ghosts. `DamageRing` keeps, for each of the last `3` frames, a bitmap with one bit per `16 x 16` tile (`1,020` bytes at `1920 x 1080`, `4,050` at `3840 x 2160`) derived from that frame's rectangles; the union is a bitwise OR, exact at tile granularity, and does not grow a rectangle list. Age `0`, or an age above `3`, means the whole target. With the retained shadow frame of item 4 the union decides only what is copied to the target buffer; only this frame's damage is binned and rasterized.
2. **Front-to-Back Opaque Tile Occlusion Culling**:
   - The viewport is partitioned into L1-cache-resident **`16 x 16` pixel micro-tiles** (`1,024` bytes/tile in `Bgra8Premul` — fits 32 tiles inside a 32 KiB L1d cache!).
   - During binning, opaque rects (and the inset opaque cores of rounded rectangles per `compute_opaque_rrect_core_q6`) walk **front-to-back** per tile: once an opaque primitive covers a `16 x 16` tile completely (`alpha == 255`, no rounded corner inside tile), all older primitives underneath that tile are **skipped completely** (`0` background clear, `0` overdraw!).
3. **Zero-Float Fixed-Point Analytical Primitives (`simd<int32, 4>` / `simd<uint8, 16>`)**:
   - **Rounded Rectangles & Per-Side Borders**: Exact `Q26.6` integer quadrant SDF ($q = |p| - \text{half} + r$, using deterministic integer Newton/bit-by-bit `isqrt64` only inside the $r \times r$ corner quadrants—straight edges are pure `max(qx, qy)` with zero square roots!). A distance rounded to `1/64 px` moves coverage by `4/255`, so the corner distance keeps 10 fraction bits: `isqrt64_det((dx*dx + dy*dy) << 8)` on `Q26.6` deltas yields `1/1024 px` units.
   - **Analytical `O(1)` Box Shadows (Zero Multi-Pass Blur Buffers)**: Precomputed 256-entry `Q16.16` `ERF_LUT` implementing Evan Wallace / Raph Levien's closed-form Gaussian-box convolution $F(u) = \frac{1}{2} + \frac{1}{2}\operatorname{erf}(u)$ across 4 Y-quadrature offsets for rounded corners. The height of the box, as seen from the pixel, is cut into four equal parts of what lies within $\pm\frac{15}{8}\sigma$, the two outer ones going on to the ends of the box; each has the weight $F$ gives it exactly, and the width that the shape has in its middle. So a shadow with square corners is exact, and one with round corners off the true integral by `10.3/255` at most, half as much as with four samples of the density over $\pm 3\sigma$ (`1` single pass per shadow tile, bit-identical across x86_64 and ARM64; the comparison with `npkvulkan`'s `erf7` fragment shader is `AT-RINT-15`'s, in the integration repository). The four taps are needed only in rows within `r + 15/8 * sigma` of a corner. Elsewhere all four have the same width, and one with the sum of their weights gives the same number.
   - **`4xN` Sparse-Strip Vector Paths & Typography**: Consumes `ftgrays`-class `Q26.6` analytical `R8Unorm` coverage masks, 5-tap FIR `[8, 77, 86, 77, 8] / 256` LCD subpixel masks, and `COLRv1` / `npkimg` `Bgra8Premul` atlas pages (rasterized, packed and evicted by `npkrender-scene`; this library only stores the pages and blits from them), composited in **gamma-correct linear light** (via `npkimg`'s `SRGB8_TO_LINEAR_Q16` table and `linear_q16_to_srgb8` for text masks, and division-free SIMD premultiplied `SrcOver` for `Bgra8Premul` sprites: `out = src + div255(dst * (255 - src.a))` with the exact rounding `t = x + 128; div255 = (t + (t >> 8)) >> 8`; a plain `>> 8` divides by 256 and turns opaque destinations translucent).
   - **Ordered `4x4` Bayer Dithered Scanout Blitter**: Converts completed `16 x 16` `Bgra8Premul` tiles directly into target scanout pitch & pixel format (`XRGB8888`, `ARGB8888`, `ABGR8888`, `RGB888`/`BGR888` 24-bit, `RGB565` 16-bit with Bayer dithering, or arbitrary `fb_bitfield` shifts).
4. **Frame Pipeline and the Retained Shadow Frame**:
   - `FbRenderer` keeps one `Bgra8Premul` frame of the target's size in ordinary memory (`7.9 MiB` at `1920 x 1080`, `31.6 MiB` at `3840 x 2160`). A frame is: bin this frame's damage, rasterize the damaged tiles into the shadow, then copy from the shadow to the target buffer the tiles in the buffer-age union. Rasterizing therefore costs the same with one, two or three buffers; only the copy grows with the age. For an opaque `XRGB8888` target the copy is `mcpy` of row spans, since the bytes are the same.
   - `FbLimits.retain_shadow = false` (for targets short of memory) drops the frame: tiles are composed in the `1,024`-byte scratch and written straight to the target, and the age union is rasterized, as the design did before this item.
   - **`ScrollRect { rect, dx, dy }`** may open a frame's command list: the shadow contents of `rect` move by whole pixels with `mmov`, the whole of `rect` joins the copy set, and only the strips the move exposed join the raster damage, together with whatever damage the caller adds. The caller asserts that the scene inside `rect` is the previous frame's, moved. Every primitive is evaluated from coordinates relative to its own origin and dithering happens in the copy, so a moved pixel equals a redrawn one bit for bit (`AT-FB-05`). Without a retained shadow, and where a layer blurs something of `rect`, `ScrollRect` is plain damage of `rect`.
   - Images are blitted `1:1` from caller-owned `Bgra8Premul` pages (`AtlasBlit` names a page and a source rectangle; a large image is a page of its own). Scaled drawing is resampled once by `npkrender-scene` (`npkimg` `PORT-IMG-11`) before submission.
5. **Execution Model: One Thread, Bands, and What SIMD Can Do Here**:
   - The first release renders on the calling thread, and no gate may assume more than one core. Threads, channels and `Mutex` are part of the language (`D-181`, `D-182`), but there is no pool library (`D-073`: one is built from thread functions and channels, as `npkgui`'s `WorkPool` does), a thread is joined by the scope that started it, so a library cannot keep workers of its own, and a slice of the shadow frame may not cross a spawn. Rasterizing bands on workers is therefore a follow-up to be measured after `WP-FB-24`'s numbers exist: the caller would start band workers in its own scope and each band's rows would have to be owned storage lent to one worker at a time. The pipeline is kept ready for it: a band is one row of tiles, `16` px high; a band reads the shared command lists and writes only its own rows of the shadow and the target, so bands can later go to workers with no change in output.
   - The copy to the target runs band by band in scanline order, whole row spans at a time, never tile by tile, so writes to a write-combining mapping stay sequential.
   - Builds target baseline x86-64 (`SSE2`): the manifest's `llc` flags carry no `-mattr`. Nitpick's `simd<T, N>` has elementwise arithmetic, bitwise operations, shifts, comparisons, lane-preserving casts and reductions, and no shuffles, no lanewise `min`/`max` or select, and no load from a slice other than the N-component constructor. The blend kernel is written to need none of them: channels are widened to `simd<uint16, 8>` (two pixels), in which `x * (255 - a) + 128` and `t + (t >> 8)` stay below `65,536` for all byte inputs, so the lane overflow checks cannot fire; the result is masked with `0x00FF` before the narrowing cast. A premultiplied source with `c <= a` keeps `src + div255(dst * (255 - a)) <= 255`; colours are checked at ingestion and pages when registered, so no clamp is needed in the loop. `simd<int32, 4>` holds one pixel per vector and is kept for the gradient parameter and the SDF, not for blending.
   - Whether the constructor and lane reads compile to vector loads and stores depends on LLVM seeing through the bounds checks. Each kernel therefore exists first as the scalar reference `AT-FB-10` needs, with one range check before the loop so that LLVM can vectorize it, and `WP-FB-08` ships per kernel whichever of the two measures faster in `wp24_bench.npk`. `simd` is a tool here, not a requirement.
   - Linear-light text is table work per covered pixel and stays scalar. Fast paths, each filled by the general function and so identical to it: coverage `0` is skipped; coverage `255` with an opaque foreground is a store; and for text over a flat background a `256`-entry coverage-to-pixel table per `(foreground, background)` pair (an `8`-entry cache) turns a pixel whose destination equals the cached background into one lookup.
6. **Cost Model and Degrade Policy**:
   - One core copies roughly a `1920 x 1080` frame per millisecond or two, so the gates of §6 are stated against `T_copy`, the time of one `mcpy` of a frame of the target's size measured in the same run. Per pixel, an opaque fill costs about what the copy does; `SrcOver` a few times that; linear-light text, radial and conic gradients, and corner shadow cells ten times or more. A `3840 x 2160` frame has four times the pixels: partial damage and `ScrollRect` keep it interactive, a full repaint on one core does not fit a `16.7 ms` frame there, and `npkrender-scene` should treat such frames as the exception.
   - Group opacity costs one extra scratch tile and one extra blend per affected tile (`TileAlphaStack`). Linear gradients step a ramp table by one add per pixel.
   - Backdrop blur is the one effect that does not fit: three box passes at full resolution cost tens of milliseconds for a full-screen layer. For `sigma >= 4 px` the blur runs on a copy reduced `4x` in each direction, which cuts the work by about `16`. A mean of `4 x 4` pixels as the reduced pixel and a bilinear way back leave patterns where there are fine lines (up to `30/255` off the curve at `sigma = 4`), so each cell takes `10 x 10` pixels (`1 3 3 1`, twice) and each pixel `3 x 3` cells (a quadratic B-spline): then the reduced way is as near to a Gaussian as the other. The boxes have ends with a weight of their own, so that every `sigma` can be had. What lies beyond the target is the mirror image of what is in it, which every pass keeps. The result is kept, in its reduced form, while no damage touches the layer's source rectangle plus its apron, and then only the part near the damage is made again; cells lie on fixed pixels of the target, so that this gives the same bits.
   - `FbQuality` is `Full`, `NoBlur` (a blurred layer shows the fallback tint its command carries) or `NoBlurNoShadow`. The caller sets it; this library never changes it and never drops a frame or part of one. `npkrender-scene` owns the policy and has `raster_ns` and `present_ns` from `perf_counters_fb.npk` to drive it.

---

## 4. Repository Layout & Frozen 11-Port Contract (`PORT-FB-01..11`)

Aligning with the existing `research/`, `roadmap/`, and `src/` folders in `shaglama/npkrender-fb` (`c6fadab`):

```
npkrender-fb/
├── LICENSE                                  # Apache-2.0
├── README.md                                # What the library does, how to use it, and its measurements
├── nitpick.toml                             # Pure Nitpick (--extra-picky=no-wildx); needs npkimg next to it, for its colour tables
├── research/
│   └── NPKRENDER-FB-MASTER-BLUEPRINT.md     # This master blueprint
├── docs/
│   └── pictures.png                         # The sixteen pictures, for the README
├── roadmap/
│   ├── MILESTONES.md                        # What was measured, and the sums of the golden scenes
│   └── PHASE0-CHECKLIST.md                  # Where the work began
├── scripts/
│   ├── ci.sh                                # Every gate, in parts that several machines can share
│   ├── build.sh                             # npkc --extra-picky=no-wildx static builder, at -O0 and -O2
│   ├── verify_seed.sh                       # Phase-0 seed -O0/-O2 parity + NIKOS SAFE gate
│   ├── verify_nikos.sh                      # Proves one entry of a program with NIKOS
│   └── nikos_gate.py                        # Prepares the IR for it and gives the verdict
├── src/
│   ├── contracts/
│   │   ├── pixel_scanout.npk                # PORT-FB-01: formats, layouts of bits, ScanoutDesc, validate_scanout_geometry
│   │   ├── primitives_fb.npk                # PORT-FB-02: FbPrimCmd, FbCmdList with its tables, FbLimits, FbQuality
│   │   ├── fb_target.npk                    # PORT-FB-09: what a renderer needs of a target
│   │   └── ext_ports.npk                    # The only file that knows npkimg
│   ├── damage/
│   │   ├── dirty_region.npk                 # PORT-FB-03: up to 16 rectangles, a bit for each tile, and the frames before
│   │   └── tile_binner.npk                  # PORT-FB-04: the commands of each tile, without what is hidden
│   ├── kernels/
│   │   ├── sdf_shadow_q6.npk                # PORT-FB-05: rectangles with corners, borders, shadows
│   │   ├── gradient_blend_simd.npk          # PORT-FB-06: rows of pixels: colours, coverage, text in linear light, blend modes, gradients
│   │   ├── sparse_strips.npk                # PORT-FB-07: outlines as coverage in strips, clips and tiles of groups
│   │   └── scanout_convert.npk              # PORT-FB-08: finished rows in the format of the target, which is never read
│   ├── backends/
│   │   ├── headless_mem.npk                 # PORT-FB-09: targets in memory, and window buffers in a sealed memfd (section 2.5)
│   │   ├── kernel_abi.npk                   # The kernel's numbers for screens, compared with its headers
│   │   ├── kms_io.npk                       # PORT-FB-10: the calls of the kernel behind a trait
│   │   ├── linux_fbdev.npk                  # PORT-FB-10: /dev/fb0, and the console's text mode back again
│   │   ├── linux_drm_kms.npk                # PORT-FB-10: /dev/dri/cardN behind the KmsIo trait: finding outputs, buffers, the screen as it was
│   │   └── linux_drm_atomic_flip.npk        # PORT-FB-10: showing a buffer without tearing, events, pause and resume
│   ├── api/
│   │   ├── npkrender_fb_api.npk             # All that other repositories import
│   │   ├── fb_renderer.npk                  # PORT-FB-11: FbRenderer: from commands and damage to a frame on its target
│   │   ├── tile_painter_fb.npk              # The commands of one tile, from the back to the front
│   │   ├── atlas_shelf_fb.npk               # Pages of coverage and of colours
│   │   ├── blur_filter_fb.npk               # The blur of what is behind a layer
│   │   ├── cursor_overlay_fb.npk            # A pointer drawn by software
│   │   └── perf_counters_fb.npk             # What a frame cost
│   └── seed/
│       └── npkrender_fb_seed.npk            # Phase-0 executable contract & NIKOS proof harness (Section 7)
├── tools/
│   └── files.npk                            # Files and arguments for the test programs
└── tests/                                   # wpNN_*.py runs wpNN_*.npk and compares; what each checks is written at its top
    ├── scene.npk, scene.py                  # Lists of commands, written in Python and read in Nitpick
    ├── player.npk, player.py                # Scripts of frames for a renderer and any target
    ├── reference.py                         # What should be drawn, by the formulas in floating point
    └── suite.py                             # Building and running, the proof gate, and numpy for the references
```

| Port ID | Module Path | Key Exported Contracts | Consumers |
| :--- | :--- | :--- | :--- |
| **`PORT-FB-01`** | `src/contracts/pixel_scanout.npk` | `PixelFormat`, `BitfieldLayout`, `layout_of`, `ScanoutDesc`, `validate_scanout_geometry` | All `npkrender-fb` tracks & `npkrender-scene` |
| **`PORT-FB-02`** | `src/contracts/primitives_fb.npk` | `FbPrimCmd` (with `ScrollRect`), `FbCmdList`, `FbGradient`, `GradientStopQ16`, `RoundClip`, `SparseStrip4x4`, `FbBlend`, `FbLimits` (with `retain_shadow` and `max_pages`), `FbQuality` | `PORT-FB-04..07`, `PORT-FB-11`, `npkrender-scene` |
| **`PORT-FB-03`** | `src/damage/dirty_region.npk` | `DirtyRegion` (`16` `RectPx`), `add_damage`, `macro_mask`, `TileBits`, `DamageRing` (per-frame tile bitmaps), `union_damage_by_buffer_age`, `ring_shown` | `PORT-FB-04`, `PORT-FB-09..11` |
| **`PORT-FB-04`** | `src/damage/tile_binner.npk` | `TileGrid16`, `match_groups`, `bin_primitives_with_occlusion`, `first_node` | `PORT-FB-11` |
| **`PORT-FB-05`** | `src/kernels/sdf_shadow_q6.npk` | `eval_rrect_sdf_q6`, `rrect_row`, `eval_rrect_border_q6`, `border_row`, `shadow_box`, `shadow_row`, `eval_box_shadow_erf_q16`, `isqrt64_det` | `PORT-FB-11` |
| **`PORT-FB-06`** | `src/kernels/gradient_blend_simd.npk` | `blend_solid_row`, `blend_cover_row`, `blend_row`, `blend_mode_row`, `mask_row`, `blit_glyph_r8_row`, `blit_glyph_lcd_row`, `eval_gradient_span_q16`, `gradient_is_good`, `build_gradient_ramp_1024` | `PORT-FB-11`, `npkrender-scene` (ramp rows for both renderers) |
| **`PORT-FB-07`** | `src/kernels/sparse_strips.npk` | `flatten_path_to_strips_q6`, `strips_in_tile`, `strips_to_mask`, `TileAlphaStack`, `apply_clip_mask_tile` | `PORT-FB-11`, `npkrender-scene` |
| **`PORT-FB-08`** | `src/kernels/scanout_convert.npk` | `flush_row_to_scanout`, `flush_tile_to_scanout` (`XRGB8888`, `ARGB8888`, `ABGR8888`, `BGR888`, Bayer `RGB565`, arbitrary `BitfieldLayout`) | `PORT-FB-09..11` |
| **`PORT-FB-09`** | `src/contracts/fb_target.npk`, `src/backends/headless_mem.npk` | `FbTarget`, `FrameOutcome`, `fb_create_headless`, `fb_open_raw`, `fb_create_shm_pool`, `fb_pool_resize`, `HeadlessTarget`, `RawScanoutTarget`, `SealedShmSwapPool` (`wl_shm` & `MIT-SHM` 2/3-buffer ring with `busy` tracking), `ShmSlotInfo`, `fb_pool_fd`, `fb_pool_slot`, `fb_pool_acquire`, `fb_pool_mark_submitted`, `fb_pool_mark_released`, `fb_pool_retire` | `PORT-FB-11`, `npkrender-scene`, `npkgui` |
| **`PORT-FB-10`** | `src/backends/kms_io.npk`, `src/backends/linux_fbdev.npk`, `src/backends/linux_drm_kms.npk`, `src/backends/linux_drm_atomic_flip.npk` | `FbdevTarget`, `fb_open_fbdev`, `fb_fbdev_close`, `fb_emergency_text_mode`, `DrmKmsTarget`, `DrmOptions`, `fb_open_drm_kms`, `fb_open_drm_kms_from_fd` (a descriptor of `logind`), `fb_drm_close` (new and old calls, `DIRTYFB`, `FB_DAMAGE_CLIPS`, the screen as it was), `KmsIo`, `fb_drm_event_fd`, `fb_drm_dispatch_events`, `fb_drm_pause`, `fb_drm_resume`, `fb_drm_rescan_outputs`, `fb_drm_set_mode`, `fb_drm_scanout_formats`, `fb_drm_import_dmabuf`, `fb_drm_present_imported`, `fb_drm_remove_imported` | `PORT-FB-11`, `npkgui` kiosk/TTY host |
| **`PORT-FB-11`** | `src/api/fb_renderer.npk`, `src/api/atlas_shelf_fb.npk`, `src/api/perf_counters_fb.npk` | `FbRenderer`, `fb_renderer`, `fb_render_frame`, `FbFrame`, `fb_set_quality`, `fb_set_cursor`, `fb_move_cursor`, `fb_forget`, `FbError`, `FbPageId`, `fb_page_create`, `fb_page_write_rect`, `fb_page_destroy`, `FbCounters` | `npkrender-scene`, `npkgui`, embedded/CLI apps |

The shapes below fix what §2.4, §2.5 and §3 need from `PORT-FB-09..11`. A renderer and its target are two values: every kind of target implements the trait `FbTarget` (`size`, `lease`, `put`, `show`), `fb_render_frame` takes any of them, and the renderer takes its size from the target. No function fails: what can go wrong is in what it returns, as `FbError` or in a `refused` flag.

```text
FrameOutcome   Presented | FlipPending | NoFreeSlot | Disconnected | Paused
PoolChange     Same | NewSlots | NewFile | Refused
ShmSlotInfo    { offset, width, height, stride, generation }
SlotLease      { ok, index, age }                                age 0 = contents undefined; not ok when every slot is busy
FbFrame        { err, outcome }                                  the outcome counts when err is None
OutputChange   Unchanged | ModesChanged | Disconnected | Connected

fb_pool_fd(pool)                          -> int64               borrowed; the toolkit sends it and does not close it
fb_pool_slot(pool, index)                 -> ShmSlotInfo
fb_pool_resize(pool, width, height)       -> PoolChange
fb_pool_acquire(pool)                     -> SlotLease
fb_pool_mark_submitted(pool, index)       -> NIL
fb_pool_mark_released(pool, index, generation) -> NIL
fb_pool_retire(pool)                      -> int64               after a resize, once the toolkit has destroyed its objects: how many files are still in use

fb_render_frame(r, pages, target, cmds, damage) -> FbFrame             for a pool: draws into the slot fb_pool_acquire last returned
fb_set_quality(r, quality)                -> NIL

fb_page_create(pages, format, width, height) -> { err, page }    R8Unorm | LcdBgra8 | Bgra8Premul; generation-counted; at most FbLimits.max_pages; pages come from fb_pages(limits), and renderers of several targets can share them
fb_page_write_rect(pages, page, x, y, w, h, bytes, stride) -> FbError    copies; a premultiplied page is checked for c <= a here
fb_page_destroy(pages, page)              -> FbError             a later AtlasBlit, GlyphMaskBlit or CoverBlit naming it draws nothing, and is counted

fb_drm_event_fd(target)                   -> int64               for the host's reactor
fb_drm_dispatch_events(target)            -> int64               flips completed; reads without blocking
fb_drm_pause(target)                      -> NIL
fb_drm_resume(target)                     -> NIL
fb_drm_rescan_outputs(target)             -> OutputChange
fb_drm_set_mode(target, index)            -> bool                one of target.modes; the next frame sets it
fb_drm_scanout_formats(target, out)       -> int64               (fourcc, modifier) pairs of the primary plane
fb_drm_import_dmabuf(target, fd, fourcc, modifier, width, height, offset[4], pitch[4]) -> int64    framebuffer id, 0 when it is refused; fb_drm_remove_imported gives it back
fb_drm_present_imported(target, fb_id, damage) -> FrameOutcome
fb_drm_close(target), fb_fbdev_close(target), fb_pool_close(pool)                  the screen as it was, and nothing left behind
fb_emergency_text_mode()                  -> NIL                 never fails; for the application's failsafe
```

---

## 5. Parallel Zero-Collision Work-Package Breakdown (`26` WPs Across 5 Tracks)

After Phase 0 (`WP-FB-01..02`), **5 concurrent worker seats (`Track A..E`)** execute in parallel with zero overlapping file paths:

| WP ID | Track | Exclusive Writable File Path(s) | Exact Deliverable & Technical Invariants | Depends On | Gate(s) |
| :--- | :---: | :--- | :--- | :--- | :--- |
| **`WP-FB-01`** | **Phase 0** | `nitpick.toml`, `src/contracts/pixel_scanout.npk`, `src/contracts/primitives_fb.npk`, `src/contracts/ext_ports.npk` | `PixelFormat`, `BitfieldLayout`, 64-bit `validate_scanout_geometry`, the pointer-free `FbPrimCmd` (including `ScrollRect`, `AtlasBlit` naming a caller-owned page, clips, layers, masks, and as a paint of every shape a gradient with the affine map from pixel space to gradient space, the extend mode, the focal point and focal radius of a radial gradient, and its `1,024`-entry ramp), `FbCmdList` with the tables that commands point into, `FbLimits` (including `retain_shadow` and `max_pages`), `FbQuality`, zero `DEF-235` banned words. | — | `AT-FB-01`, `AT-FB-02` |
| **`WP-FB-02`** | **Phase 0** | `scripts/build.sh`, `scripts/verify_seed.sh`, `scripts/verify_nikos.sh`, `scripts/nikos_gate.py`, `scripts/ci.sh`, `src/seed/npkrender_fb_seed.npk`, `tools/files.npk`, `tests/nikos_gate.py` | Out-of-tree `npkc --extra-picky=no-wildx` builder + Phase-0 `-O0 == -O2` static ELF & NIKOS `SAFE` verification script. | `WP-FB-01` | `AT-FB-03` |
| **`WP-FB-03`** | **Track A** *(Damage & Tiling)* | `src/damage/dirty_region.npk` | 16-rect `DirtyRegion` area-cost merger (merges two rects iff `area(union) <= area(a) + area(b) + 1024`), `8x8` macro-tile `uint64` mask, and `DamageRing` (`buffer_age` `1..3` + resize reset; one tile bitmap per remembered frame, union by OR, damage carried over when a frame is not presented). | `WP-FB-01` | `AT-FB-04`, `AT-FB-05` |
| **`WP-FB-04`** | **Track A** *(Damage & Tiling)* | `src/damage/tile_binner.npk` | `16 x 16` micro-tile arena binner: clamps primitive bounds to the damaged tiles and to the clips of the groups around them, walks front-to-back and ends the list of a tile at an opaque command that covers it, and leaves out groups with nothing in them. The lists are linked, so that one pass makes them. | `WP-FB-03` | `AT-FB-06` |
| **`WP-FB-05`** | **Track A** *(Damage & Tiling)* | `tests/wp03_damage.{npk,py}` | Proves zero double/triple-buffer stale-frame ghosting across 1,500 simulated runs of page flips + 100% culling of occluded background layers under opaque dialog windows. | `WP-FB-04` | `AT-FB-04..06` |
| **`WP-FB-06`** | **Track B** *(SDF & Shadows)* | `src/kernels/sdf_shadow_q6.npk` | Deterministic `isqrt64_det` (`decreases` bit-pair Newton/restoring integer sqrt), `Q26.6` per-corner `(r_tl, r_tr, r_br, r_bl)` rounded-rect & inner/outer border SDF, and 256-entry `Q16.16` `ERF_LUT` 4-tap rounded-box drop/inset shadow evaluator, which is one tap where no corner has any effect (§3 item 3). `ERF_LUT` is a literal table; `WP-FB-07` re-derives every entry. Corner distances use `isqrt64_det((dx*dx + dy*dy) << 8)` (`1/1024 px`), as `AT-FB-07` requires. | `WP-FB-01` | `AT-FB-07`, `AT-FB-08` |
| **`WP-FB-07`** | **Track B** *(SDF & Shadows)* | `tests/wp06_sdf.{npk,py}` | Verifies `<= 1/255` max SDF/border alpha delta against float64 Euclidean distance and `<= 2/255` max shadow alpha delta against a float64 evaluation of the same 4-tap `erf` quadrature, across corners, radii `0..128 px`, and blur sigmas `0.5..64 px`. The exact convolution integral is measured, too: four taps deviate from it by up to `10.3/255` (a circle at `sigma = 1 px`), and not at all with square corners. The test also recomputes `ERF_LUT` from the Maclaurin series of `erf` in `flt64` (no libm; accurate to about `1e-10` at `u = 4`) and requires every entry to match within one `Q16.16` unit, and checks that rows give the same as single pixels. Corners of a border whose sides are not equally wide are quarters of ellipses, with the usual first guess of the distance; their bound is `2.5/255`. | `WP-FB-06` | `AT-FB-07`, `AT-FB-08` |
| **`WP-FB-08`** | **Track C** *(SIMD Blend & Strips)* | `src/kernels/gradient_blend_simd.npk`, `tests/wp08_blend.{npk,py}` | Premultiplied `SrcOver` rows in `simd<uint32, 4>` with two colours in each lane (exact `/ 255`: `t = x + 128; (t + (t >> 8)) >> 8`), the 16 blend modes of CSS and `Plus`, luminance and alpha masks, `Q16.16` linear/radial/conic (`atan2_q16`) multi-stop gradient span generator, and gamma-correct linear-light `R8Unorm` + RGB/BGR 5-tap LCD subpixel glyph compositor (`npkimg` `SRGB8_TO_LINEAR_Q16` / `linear_q16_to_srgb8`) with the fast paths of §3 item 5, and the `1:1` `AtlasBlit` from caller-owned pages. Every gradient takes its colours from one ramp of `1,024` premultiplied `Bgra8` entries built by the exported `build_gradient_ramp_1024(stops, out)`: entry `i` is the stops' colour at `t = (i + 0.5) / 1024`, interpolated premultiplied in `Q16.16`, and a pixel reads entry `min(1023, floor(t * 1024))` after the extend mode. `npkrender-scene` calls the same builder for the ramp rows it writes to `npkrender-gpu`, so both renderers read the same bytes (the gradient row of the parity matrix in `NPKRENDER-INTEGRATION-BLUEPRINT.md`). A radial gradient uses the two-circle form with the focal point. | `WP-FB-01` | `AT-FB-09`, `AT-FB-10` |
| **`WP-FB-09`** | **Track C** *(SIMD Blend & Strips)* | `src/kernels/sparse_strips.npk`, `tests/wp09_strips.{npk,py}` | `vello_cpu`-inspired `4xN` sparse-strip path flattener (curves as lines within `1/64 px`, exact areas in `1/256 px`, `Q26.6` coordinate clamping defeating `CVE-2022-44638`) + bounded depth-32 `TileAlphaStack` for non-rectangular rounded/path clips and opacity groups. | `WP-FB-01` | `AT-FB-11` |
| **`WP-FB-10`** | **Track C** *(SIMD Blend & Strips)* | `src/kernels/scanout_convert.npk`, `tests/wp10_scanout.{npk,py}` | Write-only sequential streaming blitter from tile scratch or shadow row spans to the destination pitch (row spans in scanline order; plain `mcpy` when source and destination bytes agree) supporting `XRGB8888`, `ARGB8888`, `ABGR8888`, packed 24-bit `BGR888`/`RGB888`, `4x4` ordered Bayer dithered `RGB565`, and generic `fb_bitfield` packing (never reads from the `WC` destination mapping). | `WP-FB-01` | `AT-FB-12`, `AT-FB-13` |
| **`WP-FB-11`** | **Track D** *(SHM & Headless)* | `src/contracts/fb_target.npk`, `src/backends/headless_mem.npk` | `HeadlessTarget` (`Bgra8Premul` / `Xrgb8888` heap arena), `RawScanoutTarget` (UEFI GOP / embedded slice wrapper gated by `validate_scanout_geometry`), and `SealedShmSwapPool` (its own sealed memfd made through `nsys`, 2/3-slot ring with per-slot busy bit, `buffer_age` counter and `generation`; the functions and the resize rule of §2.5; no protocol code, the host reports `wl_buffer.release` / `ShmCompletion`). | `WP-FB-01`, `WP-FB-03`, `WP-FB-10` | `AT-FB-14`, `AT-FB-15` |
| **`WP-FB-12`** | **Track D** *(SHM & Headless)* | `tests/wp11_buffers.npk`, `tests/wp11_buffers.py` | Regression suite testing overflow-crafted `width`/`height`/`pitch`/`offset` (`CVE-2026-143606`, `CVE-2014-9766`, `CVE-2008-1379`), odd non-64B pitches (`7700` B/row), and sealed `memfd` `ftruncate` `EPERM` immutability (`F_GET_SEALS` on the pool's own descriptor). | `WP-FB-11` | `AT-FB-02`, `AT-FB-15` |
| **`WP-FB-13`** | **Track E** *(Linux fbdev & KMS)* | `src/backends/linux_fbdev.npk`, `tests/wp13_fbdev.npk`, `tests/wp13_fbdev.py` | Pure-`sys()` `/dev/fb0` driver: LP64 `160`-B `fb_var_screeninfo` & `80`-B `fb_fix_screeninfo` reader, `FB_TYPE_PACKED_PIXELS` & `line_length` validation, `yres_virtual` `FBIOPAN_DISPLAY` double-buffer auto-detection, `FBIO_WAITFORVSYNC`, `KD_GRAPHICS` while drawing, saved `var_screeninfo` and `KD_TEXT` restore on shutdown and error returns, and `fb_emergency_text_mode`. Last in priority among the backends: every current kernel driver also offers KMS, so this serves old and embedded systems. | `WP-FB-01`, `WP-FB-10` | `AT-FB-16` |
| **`WP-FB-14`** | **Track E** *(Linux fbdev & KMS)* | `src/backends/linux_drm_kms.npk`, `src/backends/kms_io.npk`, `src/backends/kernel_abi.npk` | `/dev/dri/cardN` mode discovery & dumb-buffer lifecycle behind the `KmsIo` trait and its `sys()` implementation: `GET_CAP`, `SET_CLIENT_CAP`, two-pass `GETRESOURCES`/`GETCONNECTOR`/`GETENCODER`/`GETCRTC`, plane and property discovery and the selection rules of §2.4 item 1, `fb_drm_rescan_outputs`, `fb_drm_scanout_formats`, `fb_drm_import_dmabuf` (`PRIME_FD_TO_HANDLE`, `ADDFB2` with modifiers, `GEM_CLOSE`), saved boot CRTC state, double/triple `CREATE_DUMB` + `MAP_DUMB` + `ADDFB2` (`XRGB8888`/`RGB565`), clean `CLOSEFB`/`RMFB` + `DESTROY_DUMB` + `SETCRTC` boot-console restorer. | `WP-FB-01`, `WP-FB-10` | `AT-FB-17`, `AT-FB-18` |
| **`WP-FB-15`** | **Track E** *(Linux fbdev & KMS)* | `src/backends/linux_drm_atomic_flip.npk`, `tests/vm_screens.npk`, `tests/vm_screens.py` | Atomic (`DRM_IOCTL_MODE_ATOMIC` `TEST_ONLY` + `NONBLOCK \| PAGE_FLIP_EVENT` + `FB_DAMAGE_CLIPS` blob) and Legacy (`DRM_IOCTL_MODE_PAGE_FLIP` + `DRM_IOCTL_MODE_DIRTYFB`) tear-free page-flipping state machine (first commit with `ALLOW_MODESET`, one flip outstanding, `FlipPending`) + non-blocking `drm_event` reader that walks records by `length` (`DRM_EVENT_FLIP_COMPLETE`), `fb_drm_pause` / `fb_drm_resume`, `fb_drm_present_imported`, & `logind`-compatible pre-opened fd constructor `fb_open_drm_kms_from_fd`. | `WP-FB-14` | `AT-FB-18`, `AT-FB-19` |
| **`WP-FB-16`** | **Integration** | `src/api/fb_renderer.npk`, `src/api/tile_painter_fb.npk`, `tests/wp16_frames.npk`, `tests/wp16_frames.py`, `tests/player.npk`, `tests/player.py`, `tests/reference.py` | `tile_painter_fb.npk`: the commands of one tile from the back to the front, with the groups that are open. Top-level `FbRenderer` orchestrating `DirtyRegion` -> `TileGrid16` binning/occlusion -> per-tile L1 scratch composition (`sdf_shadow_q6` + `gradient_blend_simd` + `sparse_strips`) -> `scanout_convert` streaming flush -> target present (`Headless`, `ShmPool`, `Fbdev`, `DrmKms`); the retained shadow frame, `ScrollRect`, band order and `FrameOutcome` of §3 items 4 and 5; `fb_set_quality`. Single-threaded. `tests/reference.py` is a slow renderer by the formulas that whole pictures are compared with. | `WP-FB-04`, `WP-FB-06`, `WP-FB-08..11`, `WP-FB-13`, `WP-FB-15` | `AT-FB-20` |
| **`WP-FB-17`** | **Integration** | `src/api/atlas_shelf_fb.npk` | Page store for `R8Unorm`, LCD `Bgra8` and colour `Bgra8Premul` atlas pages: `fb_page_create`, `fb_page_write_rect`, `fb_page_destroy`, and the lookup `AtlasBlit`, `GlyphMaskBlit` and `CoverBlit` use (the last fills coverage of an outline that was drawn into a page before with any paint). It holds pixels only. Which glyph or image sits where, and when a slot may be reused (the `last_used_epoch + 1 < E` rule), is decided by `npkrender-scene`'s `glyph_cache.npk` (`PORT-RGUI-06`) for both backends, so this module has no allocator and no eviction. Writing to a page does not damage the frame: the caller damages the rectangles that draw from it. | `WP-FB-16` | `AT-FB-20` |
| **`WP-FB-18`** | **Integration** | `src/api/blur_filter_fb.npk`, `tests/wp18_effects.npk`, `tests/wp18_effects.py` | Viewport-clipped 3-pass integer box/tent backdrop blur filter (`O(1)` sliding-window accumulator per pixel, strictly clipped to visible dirty rect + `3 * sigma` apron, so scratch memory never grows with layer size or zoom); for `sigma >= 4 px` it runs on a copy reduced `4x` per axis, and the result is reused while no damage touches the source rectangle plus apron (§3 item 6). | `WP-FB-16` | `AT-FB-21` |
| **`WP-FB-19`** | **Integration** | `src/api/cursor_overlay_fb.npk` | Software cursor sprite overlay & automatic save-under/damage-rect injector for `fbdev` and DRM drivers without a dedicated hardware cursor plane (plus optional DRM universal cursor plane hook). | `WP-FB-15`, `WP-FB-16` | `AT-FB-19` |
| **`WP-FB-20`** | **Integration** | `tests/wp20_golden.py`, `tests/golden.json` | 16-scene deterministic `-O0 == -O2` SHA-256 golden framebuffer verification suite covering nested rounded clips, Levien shadows, conic/linear gradients, Bayer `RGB565` dithering, `4xN` sparse vector paths, linear-light glyph & LCD subpixel blits, and partial-damage incremental frames vs full-repaint frames (must match **bit-for-bit**), including a `ScrollRect` sequence and each `FbQuality` level. | `WP-FB-17`, `WP-FB-18` | `AT-FB-20..22` |
| **`WP-FB-21`** | **Polish & Proof** | `tests/wp14_screens.npk`, `tests/kms_mock.npk` | The scripted `KmsIo` mock of §2.4 item 9, and a byte-offset & `ioctl` hex self-test asserting every Nitpick DRM & `fbdev` struct marshaler matches the LP64 kernel offsets (`fb_var_screeninfo = 160` B, `fb_fix_screeninfo = 80` B, `drm_mode_fb_cmd2 = 104` B with offset-72 `modifier[4]`, `drm_mode_atomic = 56` B, `drm_event_vblank = 32` B). | `WP-FB-13`, `WP-FB-15` | `AT-FB-16..18` |
| **`WP-FB-22`** | **Polish & Proof** | `tests/wp14_screens.py` | DRM fd lifecycle test on the `KmsIo` mock (and on `vkms` where it is loaded; `vgem` has no modesetting) verifying boot CRTC restoration and `DROP_MASTER` execution on both normal shutdown and error-unwind paths, the atomic-to-legacy fallback, pause and resume, a disconnect and reconnect, and a second commit refused while a flip is pending. | `WP-FB-15`, `WP-FB-21` | `AT-FB-18`, `AT-FB-19` |
| **`WP-FB-23`** | **Polish & Proof** | `src/api/perf_counters_fb.npk` | Zero-allocation per-frame telemetry (`dirty_tiles_rendered`, `tiles_culled_opaque`, `scanout_bytes_streamed`, `raster_ns`, `present_ns`) for `npkrender-scene` adaptive quality/failover diagnostics. | `WP-FB-16` | `AT-FB-20` |
| **`WP-FB-24`** | **Polish & Proof** | `tests/wp24_bench.npk`, `tests/wp24_bench.py` | Deterministic simulated `npkforge` benchmark at `1920 x 1080` and `3840 x 2160` into a `HeadlessTarget`, one thread, `-O2` with the manifest's flags: typing with cursor blink, a `3`-line scroll of the editor pane with and without `ScrollRect`, and a full repaint; `200` frames each after `20` warm-up, `CLOCK_MONOTONIC`, p50 and p99, each also as a multiple of `T_copy` measured in the same run, with the CPU model and kernel printed. The limits are `AT-FB-22`'s. | `WP-FB-20`, `WP-FB-23` | `AT-FB-22` |
| **`WP-FB-25`** | **Polish & Proof** | `roadmap/MILESTONES.md` | Machine-audited WP, Port, NIKOS SQLite check-count, and 16-scene SHA-256 golden hash ledger. | `WP-FB-20..24` | `AT-FB-01..22` |
| **`WP-FB-26`** | **Polish & Proof** | `README.md`, `src/api/npkrender_fb_api.npk`, `tests/wp26_readme.py` | Complete zero-C architecture reference, DRM/KMS & `logind` deployment guide, `wl_shm`/`MIT-SHM` usage, and `npkrender-scene` failover wiring guide. | `WP-FB-25` | `AT-FB-22` |

---

## 6. Machine-Checkable Acceptance Gates (`AT-FB-01..22`)

1. **`AT-FB-01` (100% Pure Nitpick & Zero-Wildx)**: Entire repository builds with `npkc --extra-picky=no-wildx` using **zero C files**, zero external drivers, and zero `DEF-235` banned identifiers.
2. **`AT-FB-02` (64-Bit Scanout Bounds & CVE Immunity)**: `validate_scanout_geometry` rejects 100% of overflow/OOB geometries from `CVE-2026-143606`, `CVE-2014-9766`, and `CVE-2008-1379`, plus any buffer where `((height - 1) * pitch) + (width * bpp) > avail_bytes`.
3. **`AT-FB-03` (NIKOS Formal Soundness `SAFE`)**: Core geometry, damage, SDF, blend, and dither modules pass `SROA -> ikos-pp -> ikos-analyzer` with `0` errors and `0` warnings (`SAFE`).
4. **`AT-FB-04` (16-Rect `DirtyRegion` Granularity)**: Disjoint cursor blink + status-bar clock + 4 diagnostic squiggles render only damaged `16 x 16` tiles without collapsing to a full-screen repaint: the tiles rasterized are exactly those the six rectangles touch.
5. **`AT-FB-05` (`buffer_age` `1..3` Bit-Exact Incremental Parity)**: Across a 60-frame double- and triple-buffered animation sequence, every presented backbuffer matches a fresh full-screen render of that frame **bit-for-bit** (`SHA-256` identical, `0` ghost pixels). The sequence includes skipped presents (`NoFreeSlot`, `FlipPending`), a resize, and `ScrollRect` frames, and runs with `retain_shadow` on and off.
6. **`AT-FB-06` (Front-to-Back Opaque Tile Culling)**: An opaque modal covering 50% of the screen skips 100% of underlying tile commands inside covered interior `16 x 16` tiles.
7. **`AT-FB-07` (Zero-Float `Q26.6` SDF Accuracy)**: Per-corner rounded-rectangle and border alpha stays within `<= 1/255` of coverage computed from the exact float64 Euclidean distance across all 4 quadrants (corner distance carried at `1/1024 px`; `1/64 px` is too coarse to pass).
8. **`AT-FB-08` (`O(1)` Analytical Box Shadow Parity)**: `eval_box_shadow_erf_q16` matches a `flt64` evaluation of the same 4-tap `erf` quadrature within `<= 2/255` per channel with zero temporary blur allocations, and its edge-profile path equals its four-tap path. `npkvulkan` is not an input of this gate (it is a repository of the same tier); the comparison of the two backends is `AT-RINT-15`.
9. **`AT-FB-09` (Premultiplied & Linear-Light Text Blending)**: For every coverage `0..255` and for white on black, black on white and `64` fixed colour pairs, `R8Unorm` and LCD text pixels are within `1/255` per channel of `encode(lerp(decode(dst), decode(fg), cov / 255))` evaluated in `flt64` with the exact sRGB transfer functions. Every fast path of §3 item 5 gives the same bytes as the general path.
10. **`AT-FB-10` (SIMD == Scalar Bit-Exactness)**: Vectorized `simd<uint16, 8>` and `simd<int32, 4>` compositing and gradient kernels produce **bit-for-bit identical** pixels to scalar reference functions at both `-O0` and `-O2`, over all `65,536` (source, destination) channel pairs for each alpha in a fixed set and over spans of every length `0..35` at every alignment.
11. **`AT-FB-11` (`CVE-2022-44638` Clamped `4xN` Sparse Strips)**: Extreme `±10^9` input path coordinates clamp cleanly at ingestion without `IntOverflow` traps or OOB strip indices. Where parts of an outline lie over each other within a pixel, the sum of their areas is not what they cover: `StripRange.overlaps` says so, and of what it doesn't flag at most `5 %` of random slivers thinner than a pixel are more than `12` of `255` off, in at most `3` pixels.
12. **`AT-FB-12` (Write-Only Scanout Streaming)**: `flush_tile_to_scanout` performs **zero** loads from the destination scanout mapping. Two checks: a run into a destination pre-filled with `0x00` and one pre-filled with `0xFF` give identical output bytes inside the written spans and leave every other byte as it was; and a script over the `-O2` IR of `scanout_convert` finds no `load` and no `memcpy`/`memmove` source whose pointer derives from the destination parameter.
13. **`AT-FB-13` (Bayer `RGB565` & Arbitrary Padded Pitch)**: `1920 x 1080` gradients converted to `RGB565` with padded `3,904`-byte pitch exhibit monotonic transitions at each Bayer phase, with every byte in `[0, width * 2)` of a row written and zero padding bytes outside it overwritten.
14. **`AT-FB-14` (Raw UEFI/Embedded Slice Target)**: `RawScanoutTarget` renders safely into an arbitrary aligned byte slice with caller-specified `BitfieldLayout` (including BGRX, RGBX, and 10-bit/16-bit/24-bit layouts).
15. **`AT-FB-15` (Sealed `wl_shm` / `MIT-SHM` Pool Immutability)**: `SealedShmSwapPool` enforces `F_SEAL_SHRINK | F_SEAL_GROW | F_SEAL_SEAL` (read back with `F_GET_SEALS` on the pool's descriptor, and `ftruncate` fails `EPERM`) and never writes into a slot whose `busy` flag is set (allocating a 3rd slot on contention, then answering `NoFreeSlot`). Slot ages follow §2.5 across a scripted release order, a resize that fits keeps the pool and changes `generation`, one that does not fit creates one new pool, and a retired pool leaves no descriptor or mapping behind.
16. **`AT-FB-16` (LP64 `fbdev` Binary ABI Exactness)**: `wp14_screens.py` verifies `fb_var_screeninfo` (`160` B) and `fb_fix_screeninfo` (`80` B, `line_length` @ `48`) against kernel layout constants.
17. **`AT-FB-17` (LP64 DRM/KMS Binary ABI Exactness)**: `wp14_screens.py` verifies all 28 DRM `ioctl` hex codes and struct sizes (`drm_mode_fb_cmd2 = 104` B, `drm_mode_crtc = 104` B, `drm_mode_get_connector = 80` B, `drm_mode_atomic = 56` B, `drm_event_vblank = 32` B).
18. **`AT-FB-18` (Atomic `TEST_ONLY` -> Legacy Fallback & `DIRTYFB` Support)**: When `DRM_CLIENT_CAP_ATOMIC` returns `-EOPNOTSUPP` (or `ATOMIC_TEST_ONLY` rejects a config), `DrmKmsTarget` falls back to `SETCRTC` + `PAGE_FLIP` + `DIRTYFB`. On the atomic path the recorded calls show a first commit with `ALLOW_MODESET` that sets every property of §2.4 item 1, later commits that set `FB_ID` alone, no commit while a flip is pending, and an event buffer holding two events and one unknown type parsed correctly. Run on the `KmsIo` mock.
19. **`AT-FB-19` (Boot Console CRTC Restore & `DROP_MASTER` Guarantee)**: `fb_drm_close`, `fb_fbdev_close` and every injected error return restore the saved boot `drm_mode_crtc` / `fb_var_screeninfo`, free every framebuffer and dumb buffer, and drop DRM master if this process took it, so Linux TTY consoles do not freeze on exit. After `fb_drm_pause` no commit is issued until `fb_drm_resume`, and the first present after resume or reconnect is a full modeset with every age `0`. A trap is outside this gate (§2.4 item 7). Run on the `KmsIo` mock.
20. **`AT-FB-20` (16-Scene `-O0 == -O2` Golden SHA-256 Lockstep)**: All 16 headless golden UI scenes produce identical SHA-256 digests under `-O0` and `-O2`.
21. **`AT-FB-21` (Viewport-Bounded Backdrop Blur)**: A `10,000 x 10,000` logical layer zoomed into a `1920 x 1080` viewport allocates scratch strictly bounded by `(viewport_dirty_rect + 3 * sigma)` (`<= 9 MiB` at `sigma <= 15 px`, never gigabytes). Both the reduced and the full-resolution path are within `7/255` per channel of a Gaussian in `flt64` in every pixel of random pictures full of hard edges and noise, and a frame whose damage misses the layer's source rectangle recomputes no blur.
22. **`AT-FB-22` (Sub-Millisecond Partial-Damage IDE Latency)**: In `wp24_bench.npk` (`WP-FB-24`: `HeadlessTarget`, one thread, `-O2`, baseline x86-64), with `T_copy` the p50 time of one copy of a frame of the target's size by a loop over words in the same run, at `1920 x 1080`: the single-line typing + cursor blink frame has p50 `<= 0.5 * T_copy`; the `3`-line scroll with `ScrollRect` has p50 `<= 3 * T_copy`; the full repaint has p50 `<= 8 * T_copy`. The same three are measured and printed at `3840 x 2160`, where only the typing limit is a gate. Processor time is measured. The limits were re-baselined once when the code existed: `mcpy` turned out to go byte by byte and is nearly four times slower than the loop, and a scroll copies its pane twice, so that `2 * T_copy` is the least that it can take ([milestones](../roadmap/MILESTONES.md)). Where a copy of `1920 x 1080` takes more than `6 ms`, the test says that the machine is too slow to say anything.

---

## 7. Live-Verified Phase-0 Nitpick Seed (`npkc --extra-picky=no-wildx` + NIKOS `SAFE`)

Compiled and formally verified live on **2026-12-27**:
- **`npkc --extra-picky=no-wildx`** (`3f8b455` and `2ab8d2c`) -> static zero-libc `-O0` and `-O2` ELFs both exited with **`0`**.
- **NIKOS (`opt SROA` -> `ikos-pp -opt=basic` -> `ikos-analyzer -d=var-pack-dbm-congruence -a=boa -a=dbz -a=nullity -a=prover`)** -> **`210` checks: `176` ok, `34` unreachable, `0` errors, `0` warnings**. This covers the calls the harness makes with fixed arguments, not every input, and NIKOS does not model Nitpick traps such as `IntOverflow`; discharge `npkc --obligations` for those.

```nitpick
// Phase-0 Executable Seed & NIKOS Formal Soundness Harness for npkrender-fb (shaglama/npkrender-fb).
mod:npkrender_fb_seed;

pub fixed uint32:DRM_FORMAT_XRGB8888_LE = 875713112u32; // 'X','R','2','4' = 0x34325258
pub fixed uint32:DRM_FORMAT_ARGB8888_LE = 875713089u32; // 'A','R','2','4' = 0x34325241
pub fixed uint32:DRM_FORMAT_RGB565_LE   = 909199186u32; // 'R','G','1','6' = 0x36314752

pub func:all_tiles_dirty_mask = uint64() pure never fails {
    pass ((4294967295u64 << 32u64) | 4294967295u64);
};

// 1. 64-bit Checked Scanout Stride & Mapping Validator (defeats CVE-2026-143606 fbdev overflow, CVE-2014-9766 pixman, CVE-2008-1379 MIT-SHM).
pub func:validate_scanout_geometry = bool(int64:width_px, int64:height_px, int64:bpp_bytes, int64:pitch_bytes, int64:base_off, int64:map_bytes) pure never fails {
    if ((width_px < 1i64) || (width_px > 32768i64)) { pass false; }
    if ((height_px < 1i64) || (height_px > 32768i64)) { pass false; }
    if ((bpp_bytes != 2i64) && (bpp_bytes != 3i64) && (bpp_bytes != 4i64)) { pass false; }
    int64:min_row_bytes = width_px * bpp_bytes;
    if ((pitch_bytes < min_row_bytes) || (pitch_bytes > 262144i64)) { pass false; }
    if ((base_off < 0i64) || (map_bytes <= base_off)) { pass false; }
    int64:avail_bytes = map_bytes - base_off;
    int64:total_req = ((height_px - 1i64) * pitch_bytes) + min_row_bytes;
    pass (total_req <= avail_bytes);
};

// 2. Page-Flipping `buffer_age` (1..3) Tile Damage-Ring Accumulator (prevents double/triple-buffer ghosting!).
pub func:union_damage_by_buffer_age = uint64(uint64:dmg_curr, uint64:dmg_prev1, uint64:dmg_prev2, int64:buf_age) pure never fails {
    if (buf_age == 1i64) { pass dmg_curr; }
    if (buf_age == 2i64) { pass (dmg_curr | dmg_prev1); }
    if (buf_age == 3i64) { pass (dmg_curr | dmg_prev1 | dmg_prev2); }
    // Unknown, fresh, or >3 age: mark all 64 viewport macro-tiles dirty (`~0u64`).
    pass (raw all_tiles_dirty_mask());
};

// 3. Zero-Float `Q26.6` Analytical Box / Chamfered-Corner SDF Coverage (`clamp(0.5px - d, 0, 1)` -> `0..255`).
pub func:eval_box_sdf_alpha_q6 = uint8(int64:px_q6, int64:py_q6, int64:half_w_q6, int64:half_h_q6) pure never fails {
    int64:ax = is (px_q6 < 0i64) : (0i64 - (is (px_q6 < (0i64 - 16777216i64)) : (0i64 - 16777216i64) : px_q6)) : (is (px_q6 > 16777216i64) : 16777216i64 : px_q6);
    int64:ay = is (py_q6 < 0i64) : (0i64 - (is (py_q6 < (0i64 - 16777216i64)) : (0i64 - 16777216i64) : py_q6)) : (is (py_q6 > 16777216i64) : 16777216i64 : py_q6);
    int64:hw = is (half_w_q6 < 0i64) : 0i64 : (is (half_w_q6 > 16777216i64) : 16777216i64 : half_w_q6);
    int64:hh = is (half_h_q6 < 0i64) : 0i64 : (is (half_h_q6 > 16777216i64) : 16777216i64 : half_h_q6);
    int64:dx = ax - hw;
    int64:dy = ay - hh;
    int64:d_q6 = is (dx > dy) : dx : dy;
    // 0.5 px = 32 in Q26.6; coverage spans d_q6 in [-32, +32] -> [64, 0]
    int64:cov_q6 = is (d_q6 <= (0i64 - 32i64)) : 64i64 : (is (d_q6 >= 32i64) : 0i64 : (32i64 - d_q6));
    int64:alpha = ((cov_q6 * 255i64) + 32i64) >> 6i64;
    pass (alpha =>! uint8);
};

// 4. Premultiplied `Bgra8Premul` Porter-Duff `SrcOver` Compositor (`out = src + round(dst * (255 - src.a) / 255)`).
// `>> 8` alone is a divide by 256: it would turn an opaque destination translucent. `div255_round` is exact for every product of two bytes.
pub func:div255_round = uint32(uint32:x) pure never fails {
    uint32:c = is (x > 65025u32) : 65025u32 : x;
    uint32:t = c + 128u32;
    pass ((t + (t >> 8u32)) >> 8u32);
};

pub func:blend_premul_src_over_bgra = uint32(uint32:dst_px, uint32:src_px) pure never fails {
    uint32:sa = (src_px >> 24u32) & 255u32;
    if (sa == 0u32) { pass dst_px; }
    if (sa == 255u32) { pass src_px; }
    uint32:inv_a = 255u32 - sa;

    uint32:sb = src_px & 255u32;
    uint32:sg = (src_px >> 8u32) & 255u32;
    uint32:sr = (src_px >> 16u32) & 255u32;

    uint32:db = dst_px & 255u32;
    uint32:dg = (dst_px >> 8u32) & 255u32;
    uint32:dr = (dst_px >> 16u32) & 255u32;
    uint32:da = (dst_px >> 24u32) & 255u32;

    uint32:ob_raw = sb + (raw div255_round(db * inv_a));
    uint32:og_raw = sg + (raw div255_round(dg * inv_a));
    uint32:or_raw = sr + (raw div255_round(dr * inv_a));
    uint32:oa_raw = sa + (raw div255_round(da * inv_a));

    uint32:ob = is (ob_raw > 255u32) : 255u32 : ob_raw;
    uint32:og = is (og_raw > 255u32) : 255u32 : og_raw;
    uint32:or_ch = is (or_raw > 255u32) : 255u32 : or_raw;
    uint32:oa = is (oa_raw > 255u32) : 255u32 : oa_raw;

    pass (ob | (og << 8u32) | (or_ch << 16u32) | (oa << 24u32));
};

// 5. Ordered 2x2 Bayer Dithered `XRGB8888 -> RGB565` Scanout Quantizer (eliminates 16-bit panel gradient banding).
pub func:pack_dithered_rgb565 = uint16(uint8:r8, uint8:g8, uint8:b8, int64:x_px, int64:y_px) pure never fails {
    int64:ix = (is (x_px < 0i64) : 0i64 : x_px) & 1i64;
    int64:iy = (is (y_px < 0i64) : 0i64 : y_px) & 1i64;
    // 2x2 Bayer matrix `[0, 2; 3, 1]` scaled to 0..6 for 5-bit RB and 0..3 for 6-bit G
    int64:bayer = is (iy == 0i64) : (is (ix == 0i64) : 0i64 : 2i64) : (is (ix == 0i64) : 3i64 : 1i64);
    int64:rb_dith = bayer * 2i64;
    int64:r_add = (r8 => int64) + rb_dith;
    int64:g_add = (g8 => int64) + bayer;
    int64:b_add = (b8 => int64) + rb_dith;
    uint16:r5 = ((is (r_add > 255i64) : 255i64 : r_add) >> 3i64) =>! uint16;
    uint16:g6 = ((is (g_add > 255i64) : 255i64 : g_add) >> 2i64) =>! uint16;
    uint16:b5 = ((is (b_add > 255i64) : 255i64 : b_add) >> 3i64) =>! uint16;
    pass ((r5 << 11u16) | (g6 << 5u16) | b5);
};

pub func:nikos_proof_harness = int32() never fails {
    // 1. Valid 1920x1080 XRGB8888 DRM dumb buffer with 64-byte padded pitch (`7680` bytes/line -> `8,294,400` bytes)
    if (!(raw validate_scanout_geometry(1920i64, 1080i64, 4i64, 7680i64, 0i64, 8294400i64))) { pass 1i32; }
    // Reject truncated shm pool (`8,294,399` bytes -> SIGBUS hazard!) and pitch narrower than width*bpp (`7600 < 7680`)
    if (raw validate_scanout_geometry(1920i64, 1080i64, 4i64, 7680i64, 0i64, 8294399i64)) { pass 2i32; }
    if (raw validate_scanout_geometry(1920i64, 1080i64, 4i64, 7600i64, 0i64, 8294400i64)) { pass 3i32; }

    // 2. Triple-buffer (`age = 3`) unions all 3 damage masks; `age = 0` marks full screen dirty
    if ((raw union_damage_by_buffer_age(1u64, 2u64, 4u64, 3i64)) != 7u64) { pass 4i32; }
    if ((raw union_damage_by_buffer_age(1u64, 2u64, 4u64, 0i64)) != (raw all_tiles_dirty_mask())) { pass 5i32; }

    // 3. Analytical box SDF: interior (`d = -64 <= -32 -> 255`), exact edge (`d = 0 -> ~128`), exterior (`d = +64 >= 32 -> 0`)
    if ((raw eval_box_sdf_alpha_q6(0i64, 0i64, 640i64, 640i64)) != 255u8) { pass 6i32; }
    uint8:edge_a = raw eval_box_sdf_alpha_q6(640i64, 0i64, 640i64, 640i64);
    if ((edge_a < 127u8) || (edge_a > 128u8)) { pass 7i32; }
    if ((raw eval_box_sdf_alpha_q6(704i64, 0i64, 640i64, 640i64)) != 0u8) { pass 8i32; }

    // 4. Premultiplied SrcOver: 50% white (`0x80808080` = 2155905152) over opaque black (`0xFF000000` = 4278190080) -> alpha 255, RGB 128
    uint32:blended = raw blend_premul_src_over_bgra(4278190080u32, 2155905152u32);
    if (((blended >> 24u32) != 255u32) || ((blended & 255u32) != 128u32)) { pass 9i32; }
    // Opaque white under a nearly transparent white (`0x01010101`) stays exactly opaque white
    if ((raw blend_premul_src_over_bgra(4294967295u32, 16843009u32)) != 4294967295u32) { pass 11i32; }

    // 5. RGB565 pure white `(255, 255, 255)` -> `0xFFFF` (`65535u16`) without overflow
    if ((raw pack_dithered_rgb565(255u8, 255u8, 255u8, 1i64, 0i64)) != 65535u16) { pass 10i32; }

    pass 0i32;
};

func:main = int32(cstring[]:argv) {
    if (argv.len < 0i64) { exit 2i32; }
    exit (raw nikos_proof_harness());
};

// Exit codes: nitpick-libs/PLAYBOOK.md section 3 (DriverLeak = 103 is this stack's own; the PLAYBOOK assigns none).
func:failsafe = int32(Error:e) {
    pick (e) {
        (OutOfBounds)       { exit 94i32; },
        (IntOverflow)       { exit 93i32; },
        (DivByZero)         { exit 97i32; },
        (DivOverflow)       { exit 98i32; },
        (ShiftRange)        { exit 115i32; },
        (LimitViolated)     { exit 109i32; },
        (DecreasesViolated) { exit 108i32; },
        (HeapOom)           { exit 92i32; },
        (HeapBadRequest)    { exit 91i32; },
        (StackExhausted)    { exit 106i32; },
        (MachineFault)      { exit 107i32; },
        (Unreachable)       { exit 95i32; },
        (WildLeak)          { exit 96i32; },
        (DriverLeak)        { exit 103i32; },
        (*)                 { exit 99i32; }
    }
    exit 9i32;
};
```
