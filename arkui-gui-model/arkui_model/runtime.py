"""Lightweight ArkUI declarative runtime signal parsers and probe protocol.

Zero device/transport coupling in the parsers; `ShellArkUIProbe` is a user-glue
implementation using `testing_core.Device.shell` and `capture_screenshot`.
"""

from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass
from typing import Any, Protocol

try:
    from PIL import Image
except ImportError:
    Image = None

_COUNT_RE = re.compile(r"Count:\s*\d+")


@dataclass(frozen=True)
class ArkUIRouterPage:
    index: int
    name: str
    path: str = ""
    params: str = ""
    components: int = 0

    @property
    def full_path(self) -> str:
        if self.path and self.name:
            return f"{self.path}{self.name}"
        return self.name or self.path


@dataclass(frozen=True)
class ArkUIRuntimeSignal:
    """Lightweight declarative ArkUI runtime snapshot (~130ms, ~2.7KB)."""

    win_id: int | None = None
    in_foreground: bool = True
    router_stack: tuple[ArkUIRouterPage, ...] = ()
    nav_destinations: tuple[str, ...] = ()
    overlay_sheets: int = 0
    overlay_modals: int = 0
    overlay_masks: int = 0
    ui_node_count: int | None = None
    tx_flags: str = ""
    vsync_id: int | None = None
    frame_dhash: str = ""

    @property
    def router_paths(self) -> tuple[str, ...]:
        """Full ordered Router stack paths (preserves Back-stack distinction)."""
        return tuple(p.full_path for p in self.router_stack if p.full_path)

    @property
    def router_top(self) -> str:
        return self.router_stack[-1].full_path if self.router_stack else ""

    @property
    def normalized_nav(self) -> tuple[str, ...]:
        return tuple(_COUNT_RE.sub("Count:*", d) for d in self.nav_destinations)

    @property
    def overlay_key(self) -> str:
        return f"S{self.overlay_sheets}M{self.overlay_modals}K{self.overlay_masks}"

    @property
    def route_fingerprint(self) -> str:
        r_stack = ">".join(self.router_paths) if self.router_paths else self.router_top
        return f"fe={r_stack}|nav={'|'.join(self.normalized_nav)}|ov={self.overlay_key}"

    @property
    def exact_tx_fingerprint(self) -> str:
        return f"{self.route_fingerprint}|w={self.win_id}|cnt={self.ui_node_count}|tx={self.tx_flags}"

    @property
    def cache_bucket_key(self) -> str:
        return f"{self.route_fingerprint}|w={self.win_id}|cnt={self.ui_node_count}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "win_id": self.win_id,
            "in_foreground": self.in_foreground,
            "router_top": self.router_top,
            "router_stack": [
                {"index": p.index, "name": p.name, "path": p.path, "params": p.params, "components": p.components}
                for p in self.router_stack
            ],
            "router_depth": len(self.router_stack),
            "nav_destinations": list(self.nav_destinations),
            "overlay_sheets": self.overlay_sheets,
            "overlay_modals": self.overlay_modals,
            "overlay_masks": self.overlay_masks,
            "ui_node_count": self.ui_node_count,
            "tx_flags": self.tx_flags,
            "vsync_id": self.vsync_id,
            "frame_dhash": self.frame_dhash,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ArkUIRuntimeSignal:
        raw_stack = data.get("router_stack")
        if isinstance(raw_stack, list) and raw_stack:
            pages = tuple(
                ArkUIRouterPage(
                    index=int(p.get("index", idx + 1)),
                    name=str(p.get("name") or ""),
                    path=str(p.get("path") or ""),
                    params=str(p.get("params") or ""),
                    components=int(p.get("components") or 0),
                )
                for idx, p in enumerate(raw_stack)
                if isinstance(p, dict)
            )
        else:
            top = str(data.get("router_top") or "")
            pages = (ArkUIRouterPage(index=1, name=top),) if top else ()
        return cls(
            win_id=data.get("win_id"),
            in_foreground=bool(data.get("in_foreground", True)),
            router_stack=pages,
            nav_destinations=tuple(str(x) for x in (data.get("nav_destinations") or ())),
            overlay_sheets=int(data.get("overlay_sheets") or 0),
            overlay_modals=int(data.get("overlay_modals") or 0),
            overlay_masks=int(data.get("overlay_masks") or 0),
            ui_node_count=data.get("ui_node_count"),
            tx_flags=str(data.get("tx_flags") or ""),
            vsync_id=data.get("vsync_id"),
            frame_dhash=str(data.get("frame_dhash") or ""),
        )


class ArkUILightweightProbe(Protocol):
    def probe(self, target_bundle: str, *, include_visual: bool = False) -> ArkUIRuntimeSignal | None: ...


def hamming64(h1: str, h2: str) -> int:
    if not h1 or not h2 or len(h1) != 16 or len(h2) != 16:
        return 64
    try:
        return (int(h1, 16) ^ int(h2, 16)).bit_count()
    except ValueError:
        return 64


def compute_dhash_from_bytes(img_bytes: bytes) -> str:
    if not img_bytes:
        return ""
    if Image is not None:
        try:
            with Image.open(io.BytesIO(img_bytes)) as im:
                im = im.convert("L").resize((9, 8), Image.Resampling.BILINEAR)
                px = list(im.get_flattened_data() if hasattr(im, "get_flattened_data") else im.getdata())
                bits = 0
                for row in range(8):
                    for col in range(8):
                        bits = (bits << 1) | (1 if px[row * 9 + col] > px[row * 9 + col + 1] else 0)
                return f"{bits:016x}"
        except Exception:
            pass
    return hashlib.sha1(img_bytes).hexdigest()[:16]


def parse_windows_for_bundle(raw: str, bundle: str, pids: set[int] | None = None) -> tuple[int | None, bool]:
    """Return (active_window_id, in_foreground) from `hidumper -s WindowManagerService -a -a`."""
    focus_m = re.search(r"Focus window:\s*(\d+)", raw)
    focus_win = int(focus_m.group(1)) if focus_m else None
    short = bundle.rsplit(".", 1)[-1].lower()
    pids = pids or set()
    vis_app: list[tuple[int, int]] = []
    any_app: list[int] = []
    for line in raw.splitlines():
        parts = line.split()
        if len(parts) < 8 or not parts[2].isdigit() or not parts[3].isdigit():
            continue
        wname = parts[0]
        pid = int(parts[2])
        wid = int(parts[3])
        zord = int(parts[7])
        if (pid in pids) or (short and short in wname.lower()) or (bundle.lower() in wname.lower()):
            any_app.append(wid)
            if zord >= 0:
                vis_app.append((zord, wid))
    if vis_app:
        return max(vis_app, key=lambda x: x[0])[1], True
    if any_app:
        return any_app[0], False
    return focus_win, False


def parse_frontend(raw: str) -> tuple[ArkUIRouterPage, ...]:
    pages: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    for line in raw.splitlines():
        s = line.strip()
        m = re.match(r"Page\[(\d+)\],\s*name:\s*(.*)", s)
        if m:
            cur = {"index": int(m.group(1)), "name": m.group(2).strip(), "path": "", "params": "", "components": 0}
            pages.append(cur)
            continue
        if cur is not None:
            if s.startswith("Path:"):
                cur["path"] = s.split(":", 1)[1].strip()
            elif s.startswith("Params:"):
                cur["params"] = s.split(":", 1)[1].strip()
            elif s.startswith("Components:"):
                try:
                    cur["components"] = int(s.split(":", 1)[1].strip())
                except ValueError:
                    pass
    return tuple(ArkUIRouterPage(**p) for p in pages)


def parse_navigation(raw: str) -> tuple[tuple[str, ...], int | None, str, int | None]:
    ui_node_count: int | None = None
    tx_flags = ""
    vsync_id: int | None = None
    dests: list[str] = []
    for line in raw.splitlines():
        s = line.strip()
        m = re.search(r"UINodeCount:\s*(\d+)", s)
        if m:
            ui_node_count = int(m.group(1))
        m = re.search(r"transactionFlags:\s*(\[[^\]]*\])", s)
        if m:
            tx_flags = m.group(1)
        m = re.search(r"last vsyncId:\s*(\d+)", s)
        if m:
            vsync_id = int(m.group(1))
        if s.startswith("| [") or ("NavBar Visible" in s and not s.startswith("|->")):
            dests.append(s)
    return tuple(dests), ui_node_count, tx_flags, vsync_id


def parse_overlay(raw: str) -> tuple[int, int, int]:
    sheets = masks = modals = 0
    section = ""
    for line in raw.splitlines():
        s = line.strip()
        if "SheetMapInfo" in s:
            section = "sheet"
        elif "MaskNodeIdMapInfo" in s:
            section = "mask"
        elif "ModalListInfo" in s:
            section = "modal"
        elif s.startswith("Size:"):
            try:
                val = int(s.split(":", 1)[1].strip())
                if section == "sheet":
                    sheets = val
                elif section == "mask":
                    masks = val
                elif section == "modal":
                    modals = val
            except ValueError:
                pass
    return sheets, modals, masks


def hash_inspector_local_features(raw: str) -> str:
    """Compute a fast, bounds-free local-widget structural hash from `hidumper -inspector`."""
    if not raw:
        return ""
    tokens: list[str] = []
    cur_type = ""
    cur_compid = ""
    cur_text = ""
    cur_flags = [0, 0]  # clickable, scrollable

    def flush() -> None:
        if cur_type and (cur_compid or cur_text or cur_flags[0] or cur_flags[1]):
            norm_t = re.sub(r"\d+", "#", cur_text.strip())[:16]
            tokens.append(f"{cur_type}|{cur_compid}|{cur_flags[0]}{cur_flags[1]}|{norm_t}")

    for line in raw.splitlines():
        s = line.strip()
        if s.startswith("|->"):
            flush()
            parts = s[3:].strip().split()
            cur_type = parts[0] if parts else ""
            cur_compid = ""
            cur_text = ""
            cur_flags = [0, 0]
        elif s.startswith("| compid:") or s.startswith("compid:"):
            cur_compid = s.split(":", 1)[1].strip()
        elif s.startswith("| text:") or s.startswith("text:"):
            cur_text = s.split(":", 1)[1].strip()
        elif s.startswith("| clickable:") or s.startswith("clickable:"):
            cur_flags[0] = 1 if s.split(":", 1)[1].strip() in ("1", "true") else 0
        elif s.startswith("| scrollable:") or s.startswith("scrollable:"):
            cur_flags[1] = 1 if s.split(":", 1)[1].strip() in ("1", "true") else 0
    flush()
    if not tokens:
        return ""
    return hashlib.sha1("\n".join(sorted(set(tokens))).encode("utf-8")).hexdigest()[:16]


class ShellArkUIProbe:
    """User-glue probe querying ArkUI runtime state in a SINGLE shell RPC (~130ms)."""

    def __init__(self, device: Any) -> None:
        self._device = device
        self._cached_wid: dict[str, int] = {}

    def _resolve_wid(self, target_bundle: str) -> tuple[int | None, bool]:
        win_res = self._device.dump_windows()
        if win_res.exit_code != 0 or not win_res.output:
            return None, False
        wid, in_fg = parse_windows_for_bundle(win_res.output, target_bundle)
        if wid is not None:
            self._cached_wid[target_bundle] = wid
        return wid, in_fg

    def probe(self, target_bundle: str, *, include_visual: bool = False) -> ArkUIRuntimeSignal | None:
        wid = self._cached_wid.get(target_bundle)
        in_fg = True
        if wid is None:
            wid, in_fg = self._resolve_wid(target_bundle)
            if wid is None:
                return ArkUIRuntimeSignal(win_id=None, in_foreground=in_fg)

        cmd = (
            f"hidumper -s WindowManagerService -a '-w {wid} -frontend'; "
            f"echo '===ARKUI_SEP==='; "
            f"hidumper -s WindowManagerService -a '-w {wid} -navigation'; "
            f"echo '===ARKUI_SEP==='; "
            f"hidumper -s WindowManagerService -a '-w {wid} -overlay'"
        )
        res = self._device.shell(cmd, timeout_s=3.0)
        if res.exit_code != 0 or "bundleName:" not in (res.output or ""):
            self._cached_wid.pop(target_bundle, None)
            return None

        parts = res.output.split("===ARKUI_SEP===")
        fe_raw = parts[0] if len(parts) > 0 else ""
        nav_raw = parts[1] if len(parts) > 1 else ""
        ov_raw = parts[2] if len(parts) > 2 else ""

        # Check visibility from WindowManagerService header (no extra dump_windows RPC!)
        if "IsVisible: false" in fe_raw:
            in_fg = False

        pages = parse_frontend(fe_raw)
        nav_dests, ui_cnt, tx_flags, vsync = parse_navigation(nav_raw)
        sheets, modals, masks = parse_overlay(ov_raw)

        dhash = ""
        if include_visual:
            dhash = self.capture_local_guard(target_bundle, wid)

        return ArkUIRuntimeSignal(
            win_id=wid,
            in_foreground=in_fg,
            router_stack=pages,
            nav_destinations=nav_dests,
            overlay_sheets=sheets,
            overlay_modals=modals,
            overlay_masks=masks,
            ui_node_count=ui_cnt,
            tx_flags=tx_flags,
            vsync_id=vsync,
            frame_dhash=dhash,
        )

    def invalidate(self, target_bundle: str | None = None) -> None:
        if target_bundle is None:
            self._cached_wid.clear()
        else:
            self._cached_wid.pop(target_bundle, None)

    def probe_fused(
        self,
        target_bundle: str,
        *,
        include_runtime: bool = True,
        include_inspector: bool = True,
    ) -> tuple[ArkUIRuntimeSignal | None, str]:
        """Single-RPC fused acquisition of ArkUI runtime evidence and/or `-inspector` tree.

        - P2-Only (`include_runtime=False, include_inspector=True`): 1 RPC (~72-88ms)
        - P1+P2   (`include_runtime=True,  include_inspector=True`): 1 RPC (~180-220ms)
        - P1-Only (`include_runtime=True,  include_inspector=False`): 1 RPC (~130ms)
        Never performs implicit in-call retries on failure; invalidates cached wid for next step.
        """
        wid = self._cached_wid.get(target_bundle)
        in_fg = True
        if wid is None:
            wid, in_fg = self._resolve_wid(target_bundle)
            if wid is None:
                return ArkUIRuntimeSignal(win_id=None, in_foreground=in_fg), ""

        cmds: list[str] = []
        if include_runtime:
            cmds.append(f"hidumper -s WindowManagerService -a '-w {wid} -frontend'")
            cmds.append(f"hidumper -s WindowManagerService -a '-w {wid} -navigation'")
            cmds.append(f"hidumper -s WindowManagerService -a '-w {wid} -overlay'")
        if include_inspector:
            cmds.append(f"hidumper -s WindowManagerService -a '-w {wid} -inspector'")
        if not cmds:
            return ArkUIRuntimeSignal(win_id=wid, in_foreground=in_fg), ""

        joined = "; echo '===ARKUI_SEP==='; ".join(cmds)
        res = self._device.shell(joined, timeout_s=5.0)
        if res.exit_code != 0 or not (res.output or "").strip():
            self._cached_wid.pop(target_bundle, None)
            return None, ""

        parts = res.output.split("===ARKUI_SEP===")
        idx = 0
        fe_raw = nav_raw = ov_raw = insp_raw = ""
        if include_runtime:
            fe_raw = parts[idx] if idx < len(parts) else ""
            nav_raw = parts[idx + 1] if idx + 1 < len(parts) else ""
            ov_raw = parts[idx + 2] if idx + 2 < len(parts) else ""
            idx += 3
        if include_inspector:
            insp_raw = parts[idx] if idx < len(parts) else ""

        header_src = fe_raw or insp_raw
        if "bundleName:" not in header_src and "|->" not in insp_raw:
            self._cached_wid.pop(target_bundle, None)
            return None, ""
        if "IsVisible: false" in header_src:
            in_fg = False

        if include_runtime:
            pages = parse_frontend(fe_raw)
            nav_dests, ui_cnt, tx_flags, vsync = parse_navigation(nav_raw)
            sheets, modals, masks = parse_overlay(ov_raw)
            sig = ArkUIRuntimeSignal(
                win_id=wid,
                in_foreground=in_fg,
                router_stack=pages,
                nav_destinations=nav_dests,
                overlay_sheets=sheets,
                overlay_modals=modals,
                overlay_masks=masks,
                ui_node_count=ui_cnt,
                tx_flags=tx_flags,
                vsync_id=vsync,
                frame_dhash="",
            )
        else:
            # Extract minimal txFlags / UINodeCount from inspector header if present
            _, ui_cnt, tx_flags, vsync = parse_navigation(insp_raw[:1500])
            sig = ArkUIRuntimeSignal(
                win_id=wid,
                in_foreground=in_fg,
                ui_node_count=ui_cnt,
                tx_flags=tx_flags,
                vsync_id=vsync,
            )
        return sig, insp_raw

    def fetch_inspector_raw(self, target_bundle: str, win_id: int | None = None) -> str:
        """Fetch live ArkUI `-inspector` tree (~72ms median, includes exact bounds & flags)."""
        wid = win_id if win_id is not None else self._cached_wid.get(target_bundle)
        if wid is None:
            return ""
        res = self._device.shell(f"hidumper -s WindowManagerService -a '-w {wid} -inspector'", timeout_s=4.0)
        if res.exit_code != 0 or not res.output:
            return ""
        return res.output

    def capture_local_guard(self, target_bundle: str, win_id: int | None = None) -> str:
        """Fast (~72ms) on-device local widget feature hash via `hidumper -inspector` (zero screenshot transfer)."""
        raw = self.fetch_inspector_raw(target_bundle, win_id)
        return hash_inspector_local_features(raw) if raw else ""

    def capture_dhash(self) -> str:
        try:
            return compute_dhash_from_bytes(self._device.capture_screenshot())
        except Exception:
            return ""
