"""Reuse this image's exact ABI, sysroot, UI controller objects and link dependencies."""
import shlex
import subprocess
import sys
from pathlib import Path

here = Path(sys.argv[1])
dest = here / "build" / sys.argv[2]
manifest = Path("obj/test/testfwk/arkxtest/uitest/uitest_server.ninja")
lines = manifest.read_text().splitlines()
flags = dict(line.strip().split(" = ", 1) for line in lines if " = " in line)
inputs = next(line for line in lines if ": link " in line).split(": link ")[1].split(" | ")[0].split()
cc = "../../prebuilts/clang/ohos/linux-x86_64/llvm/bin/clang++"
deps = [p for p in inputs if not p.endswith("/server_main.o")]
missing = [p for p in deps if not Path(p).is_file()]
if missing:
    sys.exit(f"{Path.cwd()}: platform uitest link inputs not built yet (first missing: {missing[0]}).")


def run(command):
    # Clang already prints its diagnostic; don't print several hundred generated include paths on failure.
    result = subprocess.run(command)
    if result.returncode:
        sys.exit(result.returncode)


def options(*keys):
    return [arg for key in keys for arg in shlex.split(flags[key])]


obj = dest / "daemon.o"
run([
    cc, *options("defines", "include_dirs", "cflags", "cflags_cc"),
    "-I../../test/testfwk/arkxtest/uitest/server", "-fexceptions",
    "-c", here / "daemon.cpp", "-o", obj,
])
libdir = next(Path(arg[2:]) for arg in options("ldflags") if arg.startswith("-Lobj/third_party/musl/usr/lib/"))
run([
    cc, *options("ldflags"), "-s", "-o", dest / "arkui_daemon",
    libdir / "Scrt1.o", libdir / "crti.o", "-Wl,--start-group", obj,
    *deps, *options("libs"), "-Wl,--end-group", libdir / "crtn.o",
])
