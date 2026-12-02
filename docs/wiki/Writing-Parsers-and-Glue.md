# Writing Parsers and Glue

In the v0.3 vertical split, `testing_core` returns **raw command outputs** (`ShellResult`) and defines **typed parsed models** (`LayoutTree`, `CrashRecord`, `BundleInfo`, `ProcessInfo`, `ProcessCounters`, `ForegroundState`, `CommonEventList`, `HapManifest`).

Parsing raw HarmonyOS output formats belongs to **user glue** so that OS-version format changes never require modifying `testing_core` or the testing tools.

## The `Parser` Protocol

Your parser class must implement the 9 methods of `testing_core.Parser`:

```python
from pathlib import Path
from typing import Protocol
from testing_core import (
    BundleInfo,
    CommonEventList,
    CrashRecord,
    ForegroundState,
    HapManifest,
    LayoutTree,
    ProcessCounters,
    ProcessInfo,
)

class Parser(Protocol):
    def layout(self, raw: str) -> LayoutTree: ...
    def crash(self, raw: str) -> CrashRecord | None: ...
    def native_crashes(self, raw: str) -> tuple[CrashRecord, ...]: ...
    def bundle(self, raw: str) -> BundleInfo | None: ...
    def processes(self, raw: str, bundle_name: str) -> ProcessInfo: ...
    def counters(self, raw: str) -> ProcessCounters: ...
    def foreground(self, raw: str, bundle_name: str) -> ForegroundState: ...
    def common_events(self, raw: str, bundle_name: str) -> CommonEventList: ...
    def manifest(self, path: Path) -> HapManifest: ...
```

## Reference Implementation Skeleton

Below is a minimal, self-contained `HarmonyParser` skeleton you can adapt for your target HarmonyOS version:

```python
import json
import re
import zipfile
from pathlib import Path
from testing_core import (
    BundleInfo,
    BundleModuleInfo,
    CommonEventList,
    CrashRecord,
    ForegroundState,
    HapManifest,
    LayoutNode,
    LayoutTree,
    ProcessCounters,
    ProcessInfo,
)

_BOUNDS_RE = re.compile(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")

class HarmonyParser:
    def __init__(self) -> None:
        self._pids: dict[str, set[int]] = {}

    def layout(self, raw: str) -> LayoutTree:
        if not raw.strip():
            return LayoutTree(())
        data = json.loads(raw)
        attrs = data.get("attributes") or {}
        m = _BOUNDS_RE.search(str(attrs.get("bounds") or ""))
        bounds = tuple(int(m.group(i)) for i in range(1, 5)) if m else None
        node = LayoutNode(
            node=data,
            attrs=attrs,
            depth=0,
            parent_index=None,
            sibling_index=0,
            preorder=0,
            explicit_bundle=str(attrs.get("bundleName") or ""),
            effective_bundle=str(attrs.get("bundleName") or ""),
            explicit_page=str(attrs.get("pagePath") or ""),
            effective_page=str(attrs.get("pagePath") or ""),
            bounds=bounds,
        )
        return LayoutTree((node,))

    def crash(self, raw: str) -> CrashRecord | None:
        if not raw.strip():
            return None
        mod = re.search(r"Module name:\s*(\S+)", raw)
        err = re.search(r"Error name:\s*(\S+)", raw)
        msg = re.search(r"Error message:\s*([^\r\n]*)", raw)
        frames = [ln.strip() for ln in raw.splitlines() if ln.strip().startswith("at ")]
        if not err and not frames:
            return None
        return CrashRecord(
            bundle_name=mod.group(1) if mod else "",
            error_name=err.group(1) if err else "Error",
            error_message=msg.group(1).strip() if msg else "",
            stack_frames=frames,
            raw_log=raw,
        )

    def native_crashes(self, raw: str) -> tuple[CrashRecord, ...]:
        return ()

    def bundle(self, raw: str) -> BundleInfo | None:
        start = raw.find("{")
        if start == -1:
            return None
        doc = json.loads(raw[start:])
        name = str(doc.get("name") or "")
        uid = doc.get("uid")
        modules = []
        abilities = []
        for mod in doc.get("hapModuleInfos") or []:
            mod_name = str(mod.get("moduleName") or "")
            hap_path = str(mod.get("hapPath") or "")
            mod_abs = tuple(str(a.get("name")) for a in (mod.get("abilityInfos") or []) if a.get("name"))
            abilities.extend(mod_abs)
            modules.append(BundleModuleInfo(module_name=mod_name, hap_path=hap_path, abilities=mod_abs))
        return BundleInfo(
            bundle_name=name,
            entry_module=str(doc.get("entryModuleName") or ""),
            uid=int(uid) if uid is not None else None,
            abilities=tuple(abilities),
            modules=tuple(modules),
            version_code=doc.get("versionCode"),
            version_name=str(doc.get("versionName") or ""),
        )

    def processes(self, raw: str, bundle_name: str) -> ProcessInfo:
        # HarmonyOS `ps -A` truncates CMD to the last 15 characters
        # (e.g. "com.xunmeng.pinduoduo.hos" -> "g.pinduoduo.hos").
        pids = []
        tail15 = bundle_name[-15:]
        for line in raw.splitlines():
            parts = line.split()
            if len(parts) < 2:
                continue
            cmd = parts[-1]
            if cmd == bundle_name or cmd == tail15 or (len(cmd) >= 8 and bundle_name.endswith(cmd)):
                if parts[0].isdigit():
                    pids.append(int(parts[0]))
        if pids:
            self._pids[bundle_name] = set(pids)
        return ProcessInfo(alive=bool(pids), pid=pids[0] if pids else None, pids=tuple(pids))

    def counters(self, raw: str) -> ProcessCounters:
        return ProcessCounters(pid=0, start_tick=0, cpu_ns=0, pss_bytes=0)

    def foreground(self, raw: str, bundle_name: str) -> ForegroundState:
        # HarmonyOS `hidumper -s WindowManagerService -a -a` reports
        # `Focus window: <winId>` and a table row `<WindowName> <DisplayId> <Pid> <WinId> ...`.
        if not raw.strip():
            return ForegroundState.UNKNOWN
        if bundle_name in raw:
            return ForegroundState.FOREGROUND
        m = re.search(r"Focus window:\s*(\d+)", raw)
        if not m:
            return ForegroundState.UNKNOWN
        focus_win = m.group(1)
        known_pids = self._pids.get(bundle_name, set())
        short_win = bundle_name.rsplit(".", 1)[-1]
        for line in raw.splitlines():
            parts = line.split()
            if len(parts) >= 4 and parts[3] == focus_win:
                wname, pid_s = parts[0], parts[2]
                if (pid_s.isdigit() and int(pid_s) in known_pids) or wname.startswith(short_win):
                    return ForegroundState.FOREGROUND
                return ForegroundState.BACKGROUND
        return ForegroundState.UNKNOWN

    def common_events(self, raw: str, bundle_name: str) -> CommonEventList:
        events = []
        for line in raw.splitlines():
            if bundle_name in line and "event:" in line.lower():
                events.append(line.split(":", 1)[1].strip())
        return CommonEventList(events=tuple(dict.fromkeys(events)))

    def manifest(self, path: Path) -> HapManifest:
        with zipfile.ZipFile(path) as zf:
            doc = json.loads(zf.read("module.json").decode("utf-8"))
        app = doc.get("app") or {}
        mod = doc.get("module") or {}
        return HapManifest(
            source_path=path,
            bundle_name=str(app.get("bundleName") or ""),
            ability_name=str(mod.get("mainElement") or "EntryAbility"),
            module_name=str(mod.get("name") or "entry"),
            module_type=str(mod.get("type") or "entry"),
            raw_app=app,
            raw_module=mod,
        )
```

## Using the `Device.shell` Escape Hatch (Glue Only)

`testing_core.Device.shell(command, timeout_s=30.0)` is available exclusively to **user glue** (not tools). Use it when implementing optional tool extension `Protocol`s—for example:
- `ahatest.TracerBackend` (reading live uprobe/collector streams)
- `fastbot2_harmony.ShellExtension` (running custom shell events)
- `sapienz_harmony.EvdevInjector` (probing `/sys/class/input` and invoking `evemu-event`)
- `odin_hos.CounterObserver` (sampling `/proc/<pid>/stat` and `smaps_rollup`)
