#!/usr/bin/env python3
"""WP-26: the examples of the README compile and do what it says, and every function that it names is in the file that others import."""

import os
from pathlib import Path
import re
import subprocess
import tempfile

from suite import ROOT, SCRIPTS

TEXT = (ROOT / "README.md").read_text()
FAILSAFE = (ROOT / "tests/wp03_damage.npk").read_text()
FAILSAFE = FAILSAFE[FAILSAFE.index("func:failsafe"):]
IMPORT = 'use "../../npkrender-fb/src/api/npkrender_fb_api.npk".*;'

card, kiosk = re.findall(r"```nitpick\n(.*?)```", TEXT, re.S)
assert card.startswith(IMPORT)
with tempfile.TemporaryDirectory(prefix="npkrender-fb-readme-") as folder:
    here = os.path.relpath(ROOT, folder)
    # The second one opens a device that is no screen here
    (Path(folder) / "example.npk").write_text(f"""mod:example;
use "{here}/src/api/npkrender_fb_api.npk".*;
{card[len(IMPORT):]}
func:picture = bool(int64:n, FbCmdList->:l, DirtyRegion->:d) never fails {{
    drop list_push(@l.cmds, NO_CMD);
    drop damage_everything(d);
    pass n < 3i64;
}};

{kiosk.replace("/dev/dri/card0", "/dev/null")}
func:main = int32(cstring[]:argv) {{
    if (argv.len > 1i64) {{ exit 3i32; }}
    if ((raw card()) != 4294967295u32) {{ exit 1i32; }}
    if (raw kiosk()) {{ exit 2i32; }}
    exit 0i32;
}};
{FAILSAFE}""")
    subprocess.run([SCRIPTS / "build.sh", "-o", folder, f"{folder}/example.npk"], check=True, stdout=subprocess.DEVNULL)
    for level in "O0", "O2":
        assert subprocess.run([f"{folder}/example.{level}"]).returncode == 0, level

api = (ROOT / "src/api/npkrender_fb_api.npk").read_text()
named = {n for row in re.findall(r"^\| (?:Commands|Frames|Pages|Memory|Windows|Screens) \|(.*)", TEXT, re.M) for n in re.findall(r"`(\w+)`", row)} - {"counters", "pages"}
assert len(named) > 45
for name in named:
    modules = [p for p in (ROOT / "src").rglob("*.npk") if re.search(rf"^pub (?:func|trait|struct|fixed \w+):{name}\b", p.read_text(), re.M)]
    assert any(re.search(rf'{p.stem}\.npk"\.(\*|{{[^}}]*\b{name}\b)', api) for p in modules), f"{name} is not in the API"
print(f"WP-26 PASS: both examples of the README do what it says, and the {len(named)} names of its tables are there")
