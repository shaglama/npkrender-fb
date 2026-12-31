#!/usr/bin/env python3
"""WP-13 to WP-15, WP-21, WP-22 (AT-FB-16 to 19): screens. The kernel's numbers are compared with its headers; then a kernel that is a part of the test (tests/kms_mock.npk) gives screens, takes them
away, lacks what older ones lack and refuses every call once. The screen always shows whole frames, the right ones, and in the end it is as it was before and nothing is left behind."""

from pathlib import Path
import random
import re
import shutil
import struct
import subprocess
import tempfile

import suite            # says where numpy is
import numpy as np

from player import FORMATS, Script, changed, play, some_scene
from scene import Cmd, Scene
from suite import ROOT, Program, spread

program, frames = Program(Path(__file__).with_suffix(".npk")), Program(Path(__file__).with_name("wp16_frames.npk"))

# --- The kernel's numbers. For each name of src/backends/kernel_abi.npk: the structure, its size, and fields with their places
TABLE = {
    "RES": ("drm_mode_card_res", 64, "CRTCS=crtc_id_ptr@8 CONNECTORS=connector_id_ptr@16 ENCODERS=encoder_id_ptr@24 CRTC_COUNT=count_crtcs@36 CONNECTOR_COUNT=count_connectors@40 ENCODER_COUNT=count_encoders@44"),
    "CON": ("drm_mode_get_connector", 80, "ENCODERS=encoders_ptr@0 MODES=modes_ptr@8 PROPS=props_ptr@16 VALUES=prop_values_ptr@24 MODE_COUNT=count_modes@32 PROP_COUNT=count_props@36 ENCODER_COUNT=count_encoders@40 ENCODER=encoder_id@44 ID=connector_id@48 STATE=connection@60 MM_WIDTH=mm_width@64 MM_HEIGHT=mm_height@68"),
    "MODE": ("drm_mode_modeinfo", 68, "WIDTH=hdisplay@4 HEIGHT=vdisplay@14 REFRESH=vrefresh@24 TYPE=type@32"),
    "ENC": ("drm_mode_get_encoder", 20, "ID=encoder_id@0 CRTC=crtc_id@8 CRTCS=possible_crtcs@12"),
    "CRTC": ("drm_mode_crtc", 104, "CONNECTORS=set_connectors_ptr@0 CONNECTOR_COUNT=count_connectors@8 ID=crtc_id@12 FB=fb_id@16 VALID=mode_valid@32 MODE=mode@36"),
    "PLANES": ("drm_mode_get_plane_res", 16, "IDS=plane_id_ptr@0 COUNT=count_planes@8"),
    "PLANE": ("drm_mode_get_plane", 32, "ID=plane_id@0 CRTCS=possible_crtcs@12 FORMAT_COUNT=count_format_types@20 FORMATS=format_type_ptr@24"),
    "OBJ": ("drm_mode_obj_get_properties", 32, "PROPS=props_ptr@0 VALUES=prop_values_ptr@8 COUNT=count_props@16 ID=obj_id@20 TYPE=obj_type@24"),
    "PROP": ("drm_mode_get_property", 64, "ID=prop_id@16 NAME=name@24"),
    "BLOB": ("drm_mode_get_blob", 16, "ID=blob_id@0 LENGTH=length@4 DATA=data@8"),
    "NEWBLOB": ("drm_mode_create_blob", 16, "DATA=data@0 LENGTH=length@8 ID=blob_id@12"),
    "FB": ("drm_mode_fb_cmd2", 104, "ID=fb_id@0 WIDTH=width@4 HEIGHT=height@8 FORMAT=pixel_format@12 FLAGS=flags@16 HANDLES=handles@20 PITCHES=pitches@36 OFFSETS=offsets@52 MODIFIERS=modifier@72"),
    "DUMB": ("drm_mode_create_dumb", 32, "HEIGHT=height@0 WIDTH=width@4 BITS=bpp@8 HANDLE=handle@16 PITCH=pitch@20 SIZE=size@24"),
    "MAPDUMB": ("drm_mode_map_dumb", 16, "HANDLE=handle@0 OFFSET=offset@8"),
    "FLIP": ("drm_mode_crtc_page_flip", 24, "CRTC=crtc_id@0 FB=fb_id@4 FLAGS=flags@8 DATA=user_data@16"),
    "DIRTY": ("drm_mode_fb_dirty_cmd", 24, "FB=fb_id@0 COUNT=num_clips@12 CLIPS=clips_ptr@16"),
    "ATOMIC": ("drm_mode_atomic", 56, "FLAGS=flags@0 OBJECT_COUNT=count_objs@4 OBJECTS=objs_ptr@8 COUNTS=count_props_ptr@16 PROPS=props_ptr@24 VALUES=prop_values_ptr@32 DATA=user_data@48"),
    "PRIME": ("drm_prime_handle", 12, "HANDLE=handle@0 FILE=fd@8"),
    "CAP": ("drm_get_cap", 16, "NAME=capability@0 VALUE=value@8"),
    "EVENT": ("drm_event_vblank", 32, "TYPE=base.type@0 LENGTH=base.length@4 DATA=user_data@8"),
    "INFORMATS": ("drm_format_modifier_blob", 24, "COUNT=count_formats@8 AT=formats_offset@12 MODIFIER_COUNT=count_modifiers@16 MODIFIERS_AT=modifiers_offset@20"),
    "MODIFIER": ("drm_format_modifier", 24, "FORMATS=formats@0 FIRST=offset@8 VALUE=modifier@16"),
    "VAR": ("fb_var_screeninfo", 160, "WIDTH=xres@0 HEIGHT=yres@4 ALL_HEIGHT=yres_virtual@12 X=xoffset@16 Y=yoffset@20 BITS=bits_per_pixel@24 GREY=grayscale@28 RED=red@32 GREEN=green@44 BLUE=blue@56 ALPHA=transp@68 ACTIVATE=activate@84"),
    "FIX": ("fb_fix_screeninfo", 80, "SIZE=smem_len@24 TYPE=type@28 VISUAL=visual@36 PITCH=line_length@48"),
}
REQUESTS = {        # what it does (0 nothing, 1 the kernel reads, 2 it writes, 3 both), and its number for the structure
    "DRM_GEM_CLOSE": (1, 0x09, 8), "DRM_GET_CAP": (3, 0x0C, 16), "DRM_SET_CLIENT_CAP": (1, 0x0D, 16), "DRM_SET_MASTER": (0, 0x1E, 0), "DRM_DROP_MASTER": (0, 0x1F, 0),
    "DRM_PRIME_FD_TO_HANDLE": (3, 0x2E, 12), "DRM_GETRESOURCES": (3, 0xA0, 64), "DRM_GETCRTC": (3, 0xA1, 104), "DRM_SETCRTC": (3, 0xA2, 104), "DRM_GETENCODER": (3, 0xA6, 20),
    "DRM_GETCONNECTOR": (3, 0xA7, 80), "DRM_GETPROPERTY": (3, 0xAA, 64), "DRM_GETPROPBLOB": (3, 0xAC, 16), "DRM_RMFB": (3, 0xAF, 4), "DRM_PAGE_FLIP": (3, 0xB0, 24), "DRM_DIRTYFB": (3, 0xB1, 24),
    "DRM_CREATE_DUMB": (3, 0xB2, 32), "DRM_MAP_DUMB": (3, 0xB3, 16), "DRM_DESTROY_DUMB": (3, 0xB4, 4), "DRM_GETPLANERESOURCES": (3, 0xB5, 16), "DRM_GETPLANE": (3, 0xB6, 32),
    "DRM_ADDFB2": (3, 0xB8, 104), "DRM_OBJ_GETPROPERTIES": (3, 0xB9, 32), "DRM_ATOMIC": (3, 0xBC, 56), "DRM_CREATEPROPBLOB": (3, 0xBD, 16), "DRM_DESTROYPROPBLOB": (3, 0xBE, 4), "DRM_CLOSEFB": (3, 0xD0, 8)}
OTHERS = {"FBIOGET_VSCREENINFO": 0x4600, "FBIOPUT_VSCREENINFO": 0x4601, "FBIOGET_FSCREENINFO": 0x4602, "FBIOPAN_DISPLAY": 0x4606, "FBIO_WAITFORVSYNC": 0x40044620, "KDSETMODE": 0x4B3A, "KDGETMODE": 0x4B3B}
have = {n: int(v) for n, v in re.findall(r"^pub fixed int64:(\w+) = (\d+)i64;", (ROOT / "src/backends/kernel_abi.npk").read_text(), re.M)}
want = {n: way << 30 | size << 16 | 0x6400 | number for n, (way, number, size) in REQUESTS.items()} | OTHERS
c_names = {"DRM_GEM_CLOSE": "GEM_CLOSE", "DRM_GET_CAP": "GET_CAP", "DRM_SET_CLIENT_CAP": "SET_CLIENT_CAP", "DRM_SET_MASTER": "SET_MASTER", "DRM_DROP_MASTER": "DROP_MASTER", "DRM_PRIME_FD_TO_HANDLE": "PRIME_FD_TO_HANDLE"}
lines = [f'printf("%lld ", (long long)(unsigned){n if n in OTHERS else "DRM_IOCTL_" + c_names.get(n, "MODE_" + n[4:])});' for n in want]
for prefix, (name, size, fields) in TABLE.items():
    want[f"{prefix}_BYTES"] = size
    lines.append(f'printf("%zu ", sizeof(struct {name}));')
    for part in fields.split():
        n, field, at = re.fullmatch(r"(\w+)=([\w.]+)@(\d+)", part).groups()
        want[f"{prefix}_{n}"] = int(at)
        lines.append(f'printf("%zu ", offsetof(struct {name}, {field}));')
assert have == want, sorted(set(have.items()) ^ set(want.items()))
compared = ""
if shutil.which("cc") and Path("/usr/include/drm/drm_mode.h").exists():
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder, "abi.c")
        source.write_text("#include <stdio.h>\n#include <stddef.h>\n#include <drm/drm.h>\n#include <drm/drm_mode.h>\n#include <linux/fb.h>\n#include <linux/kd.h>\nint main(void) {" + "\n".join(lines) + "}")
        subprocess.run(["cc", source, "-o", f"{folder}/abi"], check=True)
        said = [int(v) for v in subprocess.run([f"{folder}/abi"], stdout=subprocess.PIPE, check=True).stdout.split()]
    assert said == list(want.values()), [(n, a, b) for (n, a), b in zip(want.items(), said) if a != b]
    compared = " as the headers here say, too"

# --- Screens
W, H = 130, 74
LACKS = {n: 1 << i for i, n in enumerate(("NO_DUMB", "NO_NEW_CALLS", "NEW_CALLS_REFUSE", "NO_CLOSEFB", "NO_DAMAGE", "NO_FLIP", "NO_DIRTY", "NO_MODIFIERS", "SHORT_BUFFERS", "NO_SCREEN", "CONSOLE_OFF", "NO_PLANES", "LOGIND"))}
lacking = lambda *names: sum(LACKS[n] for n in names)
KEPT, THREE, SMALL, OLD = 1, 2, 4, 8
(PICTURE, DISPATCH, PAUSE, RESUME, RESCAN, PLUG, MODES, CLOSE, REFUSE, FAULTS, CALLS, LEFT, STATE, SET_MODE, IMPORT, FORMATS_OF, SOMEBODY, FAULT, MODERN, DAMAGE, IMPORTED, MODE_COUNT, MODE_AT, CHOSEN,
 REMOVE, ALL_CALLS, PENDING, TESTS) = range(1, 29)
CONSOLE = 1 + 4 + 8                 # the framebuffer of the console, lit, and in its own mode


def wanted_pictures(jobs: list[tuple]) -> list[bytes]:
    """The same scenes from nothing, for a target in memory"""
    scripts = []
    for scene, w, h, fmt in jobs:
        script = Script()
        script.frame(scene, [])
        scripts.append(((w, h, FORMATS.index(fmt), 0, True), script))
    return [answers[-1].data for answers in play(frames, scripts, both=False)]


def session(seed: int) -> tuple[int, int, int]:
    """Frames, and a screen that is taken away, comes back, changes its modes or goes to somebody else"""
    rng = random.Random(seed)
    names = [n for n in ("NO_NEW_CALLS", "NEW_CALLS_REFUSE", "NO_CLOSEFB", "NO_DAMAGE", "NO_FLIP", "NO_DIRTY", "NO_MODIFIERS", "CONSOLE_OFF", "NO_PLANES", "LOGIND") if rng.random() < 0.2]
    how = rng.randrange(16)
    modern = not (how & OLD or {"NO_NEW_CALLS", "NEW_CALLS_REFUSE", "NO_PLANES"} & set(names))
    flips = modern or "NO_FLIP" not in names
    fmt = "Rgb565" if how & SMALL else "Xrgb8888"
    script, log = Script(), []

    def tell(name: str, *numbers: int) -> None:
        script.tell(globals()[name], *numbers)
        log.append((name, *numbers))

    # No pages here: scenes without pictures and text
    scene = some_scene(rng, W, H, [("R8Unorm", np.zeros((40, 60), np.uint8)), ("LcdBgra8", np.zeros((40, 60), np.uint32))] + [("Bgra8Premul", np.zeros((40, 60), np.uint32))] * 2)
    tell("FAULT")
    for k in range(40):
        damage = []
        if k:
            scene, damage = changed(rng, scene)
        script.frame(scene, damage)
        log.append(("frame", scene, bool(damage)))
        tell("PENDING")
        for _ in range(rng.choice((0, 1, 1, 1, 2))):
            tell("PICTURE")
            tell("DISPATCH")
        event = rng.random()
        if event < 0.05:
            tell("PAUSE")
            tell("SOMEBODY", 1)
        elif event < 0.12:
            tell("SOMEBODY", 0)
            tell("RESUME")
        elif event < 0.17:
            tell("PLUG", rng.randrange(2))
            tell("RESCAN")
        elif event < 0.22:
            tell("MODES", rng.randrange(4))
            tell("RESCAN")
        elif event < 0.25:
            tell("SET_MODE", rng.randrange(4))
        elif event < 0.27 and "LOGIND" not in names:
            tell("SOMEBODY", 1)             # without a word to the program
    tell("PLUG", 1)
    tell("RESCAN")
    tell("SOMEBODY", 0)
    tell("RESUME")
    tell("CLOSE")
    tell("FAULTS")
    tell("LEFT")
    tell("STATE")
    [answers] = play(program, [((W, H, lacking(*names), how, 0, 0), script)], both=seed % 8 == 0)

    size = lambda variant, i: ((W + 16, H), (W, H), (W, H), (W // 2, H // 2))[i] if variant != 1 else ((W + 24, H + 5), (W + 8, H + 5), (W, H), ((W + 8) // 2, (H + 5) // 2))[i]
    refresh = lambda variant, i: (60, 75 if variant == 2 else 60, 60 if variant == 3 else 30, 60)[i]
    flags = lambda i: i == 1
    mode = lambda variant, i: (size(variant, i), refresh(variant, i), flags(i))
    variant = known = 0                 # what the screen can do, and what the program knows of it
    now, plugged, connected, paused, somebody = mode(0, 1), True, True, False, False
    fresh, pending, done, front = True, None, False, None
    checks, shown = [], 0
    for (what, *rest), answer in zip(log, answers, strict=True):
        where = seed, len(checks), what, names, how
        if what == "frame":
            scene, _ = rest
            last = scene, answer
        elif what == "PENDING":
            scene, frame = last
            w, h = now[0]
            assert frame.err == "None", where
            expect = "Paused" if paused else "Disconnected" if not connected else "FlipPending" if pending else "Paused" if somebody and (fresh or frame.pending) else "Presented"
            assert frame.outcome == expect or somebody and frame.outcome == "Presented" and not answer, (*where, frame.outcome, expect)
            if frame.outcome == "Presented":
                shown += 1
                if fresh or not flips and not answer:
                    assert not answer
                    front, fresh = (scene, w, h, fmt), False
                    checks.append((frame.data, front, where))
                elif answer:
                    if front:
                        checks.append((frame.data, front, where))       # until the flip the picture before is there
                    pending = scene, w, h, fmt
                else:                           # nothing was different
                    checks.append((frame.data, (scene, w, h, fmt), where))
            elif expect == "Paused" and not paused:
                fresh, front, done = True, None, False
        elif what == "PICTURE":
            if pending:
                done = True
        elif what == "DISPATCH":
            assert answer == int(bool(pending and done)), where
            if pending and done:
                front, pending, done = pending, None, False
        elif what == "PAUSE" and not paused:
            paused, fresh, pending, front, done = True, True, None, None, False
        elif what == "SOMEBODY":
            somebody = bool(rest[0])
        elif what == "RESUME" and paused and not somebody:
            paused, fresh, pending, front, done = False, True, None, None, False
        elif what == "PLUG":
            plugged = bool(rest[0])
        elif what == "MODES":
            variant = rest[0]
        elif what == "RESCAN":
            if not plugged:
                assert answer == (2 if connected else 0), where
                if connected:
                    connected, fresh, pending, front, done = False, True, None, None, False
            else:
                expect = 3 if not connected else int(variant != known)
                assert answer == expect, (*where, answer, expect, variant, known)
                gone = now not in [mode(variant, i) for i in range(4)]
                if expect and (not connected or gone):
                    now = mode(variant, 1)
                    fresh, pending, front, done = True, None, None, False
                connected, known = True, variant
        elif what == "SET_MODE":
            assert answer == 1, where
            now = mode(known, rest[0])
            fresh, pending, front, done = True, None, None, False
        elif what in ("FAULTS", "LEFT", "FAULT"):
            assert answer == 0, (*where, answer)
        elif what == "STATE":
            # As it was; and only who became master by itself has stopped being it
            console = 8 if "CONSOLE_OFF" in names else CONSOLE
            dark = answer & 4 == 0 and "CONSOLE_OFF" in names
            assert answer & 2 == (2 if "LOGIND" in names else 0) and (answer & 13 == console or dark), (*where, answer)
    pictures = wanted_pictures([c[1] for c in checks])
    for (data, _, where), picture in zip(checks, pictures):
        assert data == picture, where
    return shown, len(checks), modern


results = spread(session, list(range(240)))
shown = sum(r[0] for r in results)
assert shown > 3000

# --- Which output, and how it is set
one = Scene([Cmd("OpaqueRect", box=(0, 0, W, H), color=0xFF204060)])
two = Scene([*one.cmds, Cmd("OpaqueRect", box=(20, 10, 60, 41), color=0xFFFFFFFF), Cmd("OpaqueRect", box=(100, 60, 110, 70), color=0xFFFF0000)])
CHANGED = [(20, 10, 60, 41), (100, 60, 110, 70)]


def ask(what: list[tuple], *names: str, how: int = KEPT, mode: tuple = (0, 0, 0), after: tuple = ("CLOSE", "FAULTS", "LEFT", "STATE")) -> list:
    """Plays frames (a scene and its damage) and questions, and then the usual ones"""
    script = Script()
    for v in what:
        if isinstance(v[0], Scene):
            script.frame(*v)
        else:
            script.tell(globals()[v[0]], *v[1:])
    for name in after:
        script.tell(globals()[name])
    w, h, refresh = mode
    [answers] = play(program, [((W, H, lacking(*names), how, w << 32 | h, refresh), script)])
    if after:
        *answers, _, faults, left, state = answers
        assert faults == left == 0 and state in (CONSOLE, 8, 0, CONSOLE + 2, 10, 2), (names, faults, left, state)
    return answers


flip = [("PICTURE",), ("DISPATCH",)]
count = lambda *names: [("CALLS", have[n]) for n in names]
frame, *said = ask([(one, []), ("FAULT",), ("CHOSEN",), ("MODERN",), ("TESTS",), *count("DRM_ATOMIC", "DRM_SETCRTC", "DRM_PAGE_FLIP"), ("MODE_COUNT",), ("MODE_AT", 1)])
assert (frame.err, frame.outcome) == ("None", "Presented") and said == [0, 15, 1, 1, 2, 0, 0, 4, 10**11 + 60 * 10**8 + H * 10**4 + W], said          # tried once, then done
said = ask([(one, []), (two, CHANGED), (one, CHANGED), ("PENDING",), *flip, *count("DRM_ATOMIC"), ("DAMAGE", -1), *(("DAMAGE", i) for i in range(4)), (one, CHANGED), (one, []), ("PENDING",), *flip, (one, []),
            ("PENDING",), *count("DRM_ATOMIC", "DRM_DIRTYFB")])
assert said[2].outcome == "FlipPending" and said[3:6] == [1, 0, 1] and said[6] == 3 and said[7] == 1 and said[8:12] == [20, 10, 60, 41]
# What was left out goes to the screen with the next frame
assert said[12].outcome == "Presented" and said[13].outcome == "FlipPending" and said[14:17] == [1, 0, 1]
assert said[17].outcome == "Presented" and said[18:] == [0, 4, 0], said[18:]              # nothing is new, so nothing is sent
assert (np.frombuffer(said[17].data, "<u4") == 0xFF204060).all()
# The old calls: one to set the mode, then flips, and what is new for drivers that copy
for names, how in ((), KEPT | OLD), (("NO_NEW_CALLS",), KEPT), (("NEW_CALLS_REFUSE",), KEPT), (("NO_PLANES",), KEPT):
    said = ask([(one, []), (two, CHANGED), *flip, (one, []), ("MODERN",), *count("DRM_ATOMIC", "DRM_SETCRTC", "DRM_PAGE_FLIP", "DRM_DIRTYFB"), ("DAMAGE", -1), *(("DAMAGE", i) for i in range(8))], *names, how=how)
    assert said[5:] == [0, int("NEW_CALLS_REFUSE" in names), 1, 1, 2, 2, *CHANGED[0], *CHANGED[1]], (names, said[5:])
said = ask([(one, []), (two, CHANGED), (one, CHANGED), *count("DRM_SETCRTC", "DRM_PAGE_FLIP", "DRM_DIRTYFB")], "NO_FLIP", "NO_DIRTY", how=KEPT | OLD)
assert [v.outcome for v in said[:3]] == ["Presented"] * 3 and said[3:] == [3, 1 + 1, 1], said[3:]
# Older kernels turn the screen off with the last picture; it is on again before that
ask([(one, []), (two, CHANGED)], "NO_CLOSEFB")
for mode, want in ((W, H, 0), (W, H, 60)), ((W, H, 30), (W, H, 30)), ((W, H, 50), (W, H, 60)), ((W // 2, H // 2, 0), (W // 2, H // 2, 60)):
    data = ask([(one, [])], mode=mode, how=0)[0].data
    assert len(data) == 4 * want[0] * want[1]
for names, how, mode, fault in (("NO_DUMB",), 1, (0, 0, 0), 1), (("NO_SCREEN",), 1, (0, 0, 0), 2), (("SHORT_BUFFERS",), 1, (0, 0, 0), 4), ((), 1, (W + 1, H, 0), 5):
    frame, said = ask([(one, []), ("FAULT",)], *names, mode=mode, how=how)
    assert frame.err == "BadArgument" and said == fault, (names, said)
# Files that are no screens, by their path and from somebody else
assert [v[:4] for v in program.batch([], [(0, 0, 0, 0, 0, 0, b"")], both=True)] == [(1, 1, 1, 1)]

# --- Pictures of somebody else
X, R = 875713112, 909199186
tiles = 144115188075855873
assert ask([("FORMATS_OF", 99), *(("FORMATS_OF", i, k) for i in range(3) for k in (0, 1))]) == [3, X, 0, R, 0, X, tiles]
assert ask([("FORMATS_OF", 99), *(("FORMATS_OF", i, k) for i in range(2) for k in (0, 1))], "NO_MODIFIERS") == [2, X, 0, R, 0]
*said, left = ask([(one, []), ("IMPORT", 78, 0), ("IMPORT", 77, tiles), *count("DRM_GEM_CLOSE"), ("LEFT",)], after=())
fb = said[2]
assert said[1] == 0 and fb > 0 and said[3] == 1
said = ask([(one, []), ("IMPORT", 77, tiles), ("IMPORTED", fb), ("PENDING",), (two, CHANGED), *flip, ("IMPORTED", fb), (two, []), ("PENDING",), *flip, ("IMPORTED", 0), ("REMOVE", fb)])
assert said[1:4] == [fb, 0, 1] and said[4].outcome == "FlipPending" and said[5:8] == [0, 1, 0] and said[8].outcome == "FlipPending" and said[9:] == [1, 0, 1, 3, 0], said[9:]
said = ask([(one, []), ("IMPORT", 77, tiles)], "NO_MODIFIERS")
assert said[1] == 0

# --- Everything is refused once
def refused(names: tuple) -> int:
    """Whatever the kernel refuses, there is a picture or a reason, and everything is given back"""
    how = KEPT | (OLD if "OLD" in names else 0)
    names = [n for n in names if n != "OLD"]
    steps = [(one, []), (two, CHANGED), *flip, (one, CHANGED), *flip, ("PAUSE",), ("RESUME",), (two, CHANGED), ("MODES", 1), ("RESCAN",), (two, CHANGED), ("IMPORT", 77, 0)]
    calls = ask([*steps, ("ALL_CALLS",)], *names, how=how, after=())[-1]
    fine = 0
    for early in True, False:               # while it is opened, which only a kernel that lacks something refuses by itself, and later
        for n in range(1, calls):
            script = Script()
            if not early:
                script.tell(REFUSE, n)
            for v in steps:
                script.frame(*v) if isinstance(v[0], Scene) else script.tell(globals()[v[0]], *v[1:])
            for name in "CLOSE", "FAULTS", "LEFT", "STATE":
                script.tell(globals()[name])
            [answers] = play(program, [((W, H, lacking(*names) | (n << 16 if early else 0), how, 0, 0), script)], both=False)
            *_, faults, left, state = answers
            # The framebuffer of the last step has nobody to give it back
            last = answers[-5]
            assert faults == 0 and left in (0, 100) and state in (CONSOLE, 8, 0), (names, n, early, faults, left, state)
            shown = [v for v in answers if not isinstance(v, int)]
            assert all(v.err in ("None", "BadArgument") for v in shown)
            fine += shown[-1].err == "None" and shown[-1].outcome == "Presented"
    return fine


tried = [refused(names) for names in ((), ("NO_NEW_CALLS",), ("OLD", "NO_CLOSEFB"), ("NO_DAMAGE", "NO_MODIFIERS"))]
assert min(tried) > 60, tried
program.no_floats()
print(f"WP-14 PASS: {len(have)} numbers of the kernel are right{compared}; {shown} frames in {len(results)} sessions with screens that come and go, other modes and other programs are on the screen as a whole "
      f"or not at all; and whatever is refused, the console has its screen again and nothing is left behind")
