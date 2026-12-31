#!/usr/bin/env python3
"""WP-13 to WP-15 on a real kernel (AT-FB-18, 19): a virtual machine whose only program is tests/vm_screens.npk draws on the graphics cards that QEMU has, by the new calls, the old ones and the old
frame buffer. Pictures of its screen are compared with frames in memory, and so is the console before and afterwards. Nothing of this machine's own screen is used.

    NPKRENDER_FB_KERNEL=vmlinuz python3 tests/vm_screens.py

The kernel has to be the one that runs here, whose modules are in /lib/modules. Distributions let only root read it in /boot; `apt-get download linux-image-$(uname -r)` and `dpkg-deb -x` give a copy.
Without a kernel, QEMU or cpio there is nothing to run, and it says so."""

import json
import os
from pathlib import Path
import platform
import random
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time

import suite            # says where numpy is
import numpy as np

from player import FORMATS, Script, changed, play, some_scene
from suite import Program, spread

KERNEL = Path(os.environ.get("NPKRENDER_FB_KERNEL", f"/boot/vmlinuz-{platform.release()}"))
MODULES = Path("/lib/modules", platform.release(), "kernel")
CARDS = {"bochs": (["-device", "VGA,edid=on,xres=1024,yres=768"], (1024, 768), ["drivers/gpu/drm/tiny/bochs"]),
         "virtio-gpu": (["-device", "virtio-gpu-pci,xres=800,yres=600"], (800, 600), ["drivers/virtio/virtio_dma_buf", "drivers/gpu/drm/virtio/virtio-gpu"]),
         "cirrus": (["-device", "cirrus-vga"], (800, 600), ["drivers/gpu/drm/tiny/cirrus-qemu"])}
drivers = {card: [next(MODULES.glob(f"{name}.ko*"), None) for name in names] for card, (_, _, names) in CARDS.items()}
missing = [name for name in ("qemu-system-x86_64", "cpio") if not shutil.which(name)] + ["a kernel that can be read"] * (not os.access(KERNEL, os.R_OK)) + ["the kernel's modules"] * (None in sum(drivers.values(), []))
if missing:
    print(f"VM skipped: {', '.join(missing)} not found")
    sys.exit()

program, frames = Program(Path(__file__).with_suffix(".npk")), Program(Path(__file__).with_name("wp16_frames.npk"))
WAIT, HOLD, PAUSE, RESUME, RESCAN, CLOSE, FAULT, FLAGS = 1, 2, 3, 4, 5, 8, 18, 19
THREE, SMALL, OLD = 2, 4, 8


def machine(card: str, case: bytes) -> tuple[list[np.ndarray], bytes]:
    """The screen each time that the program waits, and its answers"""
    options, _, _ = CARDS[card]
    with tempfile.TemporaryDirectory(prefix="npkvm-") as folder:
        root = Path(folder, "root")
        root.mkdir()
        shutil.copy(f"{program.prefix}.O2", root / "init")
        (root / "case").write_bytes(case)
        for i, module in enumerate(drivers[card]):
            shutil.copy(module, root / f"driver{i}")
        with open(f"{folder}/initrd", "wb") as out:
            subprocess.run(["cpio", "-o", "-H", "newc", "--quiet"], cwd=root, input="\n".join(["init", "case", *(f"driver{i}" for i in range(len(drivers[card])))]).encode(), stdout=out, check=True)
        fast = ["-enable-kvm", "-cpu", "host"] if os.access("/dev/kvm", os.R_OK | os.W_OK) else []
        command = ["qemu-system-x86_64", *fast, "-m", "768", "-kernel", KERNEL.resolve(), "-initrd", "initrd", "-append", "console=ttyS1 quiet panic=1", "-display", "none", "-no-reboot", "-net", "none",
                   "-serial", "unix:line,server=on,wait=off", "-serial", "file:log", "-qmp", "unix:control,server=on,wait=off", "-vga", "none", *options]
        with subprocess.Popen(command, cwd=folder, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as vm:
            try:
                for _ in range(200):
                    if Path(folder, "line").exists() and Path(folder, "control").exists():
                        break
                    time.sleep(0.05)
                line, control = socket.socket(socket.AF_UNIX), socket.socket(socket.AF_UNIX)
                line.connect(f"{folder}/line")
                control.connect(f"{folder}/control")
                line.settimeout(120)
                talk = control.makefile("rw")
                talk.readline()

                def tell(command: str, **arguments) -> None:
                    talk.write(json.dumps({"execute": command, "arguments": arguments}) + "\n")
                    talk.flush()
                    while "return" not in (said := json.loads(talk.readline())):
                        assert "error" not in said, said

                tell("qmp_capabilities")
                pictures, rest, before = [], b"", b""
                while True:
                    while b"\n" not in rest:
                        more = line.recv(1 << 16)
                        assert more, Path(folder, "log").read_text(errors="replace")[-2000:]
                        rest += more
                    said, rest = rest.split(b"\n", 1)
                    if said in (b"READY", b"HOLD", b"CLOSED"):
                        time.sleep(0.1)             # until the card has it
                        tell("screendump", filename=f"{folder}/picture")
                        data = Path(folder, "picture").read_bytes()
                        head = re.match(rb"P6\s+(\d+)\s+(\d+)\s+255\s", data)
                        pictures.append(np.frombuffer(data[head.end():], np.uint8).reshape(int(head[2]), int(head[1]), 3))
                        line.sendall(b"x")
                    elif before == b"ANSWERS":
                        return pictures, bytes.fromhex(said.decode())
                    elif said.startswith(b"driver"):
                        assert said == b"driver 0", said
                    before = said
            finally:
                vm.kill()


def session(job: tuple[str, int, bool]) -> tuple[int, int]:
    card, how, old_device = job
    w, h = CARDS[card][1]
    rng = random.Random(how + 100 * old_device)
    nothing = [("R8Unorm", np.zeros((40, 60), np.uint8)), ("LcdBgra8", np.zeros((40, 60), np.uint32))] + [("Bgra8Premul", np.zeros((40, 60), np.uint32))] * 2
    scene, script, scenes, damage = some_scene(rng, w, h, nothing), Script(), [], []
    script.tell(FAULT)
    script.tell(FLAGS)
    for k in range(10):
        if k == 8 and not old_device:           # another session has been there, for all that the program knows
            script.tell(PAUSE)
            script.tell(RESUME)
        script.frame(scene, damage)
        scenes.append(scene)
        if not old_device:
            script.tell(WAIT)
        script.tell(HOLD)
        scene, damage = changed(rng, scene)
    if not old_device:
        script.tell(RESCAN)
    script.tell(CLOSE)
    data = script.packed()
    (before, *shown, after), out = machine(card, struct.pack("<7q", len(data), old_device, how, 0, 0, 0, 0) + data)
    answers, at = [], 0
    while at < len(out):
        size, a, b, _, _ = struct.unpack_from("<5q", out, at)
        answers.append((a, b))
        at += 40 + size
    kinds = script.kinds
    assert len(answers) == len(kinds) and answers[0][0] == 0, (job, answers[:1])
    assert all(a == b == 0 for (a, b), kind in zip(answers, kinds) if kind == "frame"), job
    if not old_device:
        assert answers[1][0] & 1 == int(not how & OLD) and answers[-2][0] == 0, (job, answers[1], answers[-2])
    plain = []
    for scene in scenes:
        fresh = Script()
        fresh.frame(scene, [])
        plain.append(((w, h, FORMATS.index("Bgra8Premul"), 0, True), fresh))
    for k, (got, answer) in enumerate(zip(shown, play(frames, plain, both=False), strict=True)):
        want = answer[-1].pixels(w, h)
        want = np.stack([want >> 16 & 255, want >> 8 & 255, want & 255], axis=-1).astype(int)
        assert got.shape == want.shape, (job, k, got.shape)
        assert np.abs(got - want).max() <= (9 if how & SMALL else 0), (job, k, int((got != want).any(axis=-1).sum()))
    # The console, but for its cursor, which blinks
    assert before.shape == after.shape and (before != after).any(axis=-1).sum() <= 32, job
    return len(shown), answers[1][0]


jobs = [("bochs", 0, False), ("bochs", OLD, False), ("cirrus", SMALL, False), ("virtio-gpu", 0, False), ("virtio-gpu", OLD | THREE, False), ("bochs", 0, True), ("virtio-gpu", 0, True)]
results = spread(session, jobs, 4)
print(f"VM PASS: {sum(r[0] for r in results)} frames on three cards of QEMU with Linux {platform.release()}, by the new calls, the old ones and /dev/fb0, are on the screen pixel by pixel, and the console is back "
      "each time")
