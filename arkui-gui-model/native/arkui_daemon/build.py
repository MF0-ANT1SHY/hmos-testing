"""Reuse this image's exact ABI, sysroot, UI controller objects and link dependencies."""
import shlex
import shutil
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
deps = [p for p in inputs if not p.endswith(("/server_main.o", "/system_ui_controller.o"))]


def run(command):
    # Clang already prints its diagnostic; don't print several hundred generated include paths on failure.
    result = subprocess.run(command)
    if result.returncode:
        sys.exit(result.returncode)


def options(*keys, settings=flags):
    return [arg for key in keys for arg in shlex.split(settings[key])]


def link_input(path):
    """An in-progress image build may have the system libraries but not UiTest yet."""
    path = Path(path)
    if path.is_file():
        return path
    if not path.is_relative_to(manifest.parent):
        sys.exit(f"Missing platform link input: {path}")
    rulefile = manifest if path.suffix == ".o" else manifest.with_name(path.stem.removeprefix("lib") + ".ninja")
    rules = rulefile.read_text().splitlines()
    settings = dict(line.strip().split(" = ", 1) for line in rules if " = " in line)
    out = dest / path.name
    objects = []
    for rule in rules:
        if ": cxx " not in rule:
            continue
        _, target, _, source, *_ = rule.split()
        target = Path(target[:-1])
        if path.suffix == ".o" and target != path:
            continue
        obj = target if target.is_file() else dest / target
        if obj != target:
            obj.parent.mkdir(parents=True, exist_ok=True)
            run([cc, *options("defines", "include_dirs", "cflags", "cflags_cc", settings=settings),
                 "-c", source, "-o", obj])
        if path.suffix == ".o":
            return obj
        objects.append(obj)
    if not objects:
        sys.exit(f"No C++ build rule for {path}")
    out.unlink(missing_ok=True)
    run([Path(cc).with_name("llvm-ar"), "rcsD", out, *objects])
    return out


# API 26's CLI controller leaves a stack reference in an asynchronous IPC
# callback. Build a private corrected copy; never patch the platform checkout.
server = Path("../../test/testfwk/arkxtest/uitest/server")
for filename in ("system_ui_controller.h", "system_ui_controller.cpp"):
    shutil.copyfile(server / filename, dest / filename)
run(["patch", "--batch", "--fuzz=0", "--no-backup-if-mismatch", "-d", dest,
     "-p0", "-i", here / "accessibility-lifetime.patch"])
objects = []
for source in (here / "daemon.cpp", dest / "system_ui_controller.cpp"):
    obj = dest / (source.stem + ".o")
    run([cc, "-I" + str(dest), "-I" + str(server), *options("defines", "include_dirs", "cflags", "cflags_cc"),
         "-fexceptions", "-c", source, "-o", obj])
    objects.append(obj)
libdir = next(Path(arg[2:]) for arg in options("ldflags") if arg.startswith("-Lobj/third_party/musl/usr/lib/"))
run([
    cc, *options("ldflags"), "-s", "-o", dest / "arkui_daemon",
    libdir / "Scrt1.o", libdir / "crti.o", "-Wl,--start-group", *objects,
    *map(link_input, deps), *options("libs"), "-Wl,--end-group", libdir / "crtn.o",
])
