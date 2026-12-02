"""Two-Tier Lazy ArkUI Observing Device implementing `testing_core.SemanticDevice`.

Tier 1 (Fast Probe, ~130ms): Queries ArkUI `-frontend` + `-navigation` + `-overlay`
(+ `UINodeCount` / `txFlags` + optional render-frame dHash guard on cross-step cache hits).
Tier 2 (Demand-Driven `uitest dumpLayout`, ~935ms): Invoked only on cache miss or
periodic refresh, and embeds `__arkui_runtime__` metadata into the returned JSON so
every downstream tool fuses declarative ArkUI runtime state with zero extra RPCs.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from testing_core import (
    DeviceCapabilities,
    InputAction,
    InstallResult,
    IntentCommandSpec,
    ShellResult,
)

from .inspector import IncrementalInspectorRefiner
from .runtime import ArkUILightweightProbe, ArkUIRuntimeSignal, hamming64


@dataclass
class LazyCacheStats:
    total_dump_calls: int = 0
    hits_consecutive_tx: int = 0
    hits_inspector_synth: int = 0
    hits_equiv_cache: int = 0
    full_uitest_dumps: int = 0
    probe_ms_total: float = 0.0
    visual_ms_total: float = 0.0
    full_dump_ms_total: float = 0.0
    unique_routes: set[str] = field(default_factory=set)
    unique_navs: set[str] = field(default_factory=set)
    unique_overlays: set[str] = field(default_factory=set)

    @property
    def cache_hit_rate(self) -> float:
        if self.total_dump_calls <= 0:
            return 0.0
        return (self.hits_consecutive_tx + self.hits_inspector_synth + self.hits_equiv_cache) / self.total_dump_calls

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_dump_calls": self.total_dump_calls,
            "hits_consecutive_tx": self.hits_consecutive_tx,
            "hits_inspector_synth": self.hits_inspector_synth,
            "hits_equiv_cache": self.hits_equiv_cache,
            "full_uitest_dumps": self.full_uitest_dumps,
            "cache_hit_rate_pct": round(self.cache_hit_rate * 100.0, 1),
            "avg_probe_ms": round(self.probe_ms_total / max(self.total_dump_calls, 1), 1),
            "avg_full_dump_ms": round(self.full_dump_ms_total / max(self.full_uitest_dumps, 1), 1),
            "avg_effective_ms": round(
                (self.probe_ms_total + self.visual_ms_total + self.full_dump_ms_total)
                / max(self.total_dump_calls, 1),
                1),
            "unique_routes": len(self.unique_routes),
            "unique_navs": len(self.unique_navs),
            "unique_overlays": len(self.unique_overlays),
        }


@dataclass
class _CacheEntry:
    raw_json: str
    dhash: str
    reuses: int = 0


def _inject_runtime_json(raw_json: str, signal: ArkUIRuntimeSignal) -> str:
    """Embed `__arkui_runtime__` into root JSON object without breaking existing parsers."""
    s = raw_json.strip()
    if not s or not s.startswith("{"):
        return raw_json
    try:
        doc = json.loads(s)
        if isinstance(doc, dict):
            doc["__arkui_runtime__"] = signal.to_dict()
            return json.dumps(doc, separators=(",", ":"), ensure_ascii=False)
    except Exception:
        pass
    return raw_json


class ArkUIObservingDevice:
    """Drop-in `SemanticDevice` wrapper adding Two-Tier Lazy ArkUI Observation."""

    def __init__(
        self,
        inner: Any,
        probe: ArkUILightweightProbe,
        target_bundle: str,
        *,
        max_cache_reuses: int = 6,
        visual_hamming_threshold: int = 4,
        enable_equiv_cache: bool = True,
        enable_inspector_synthesis: bool = True,
        screen_size: tuple[int, int] = (1080, 2340),
    ) -> None:
        self._inner = inner
        self._probe = probe
        self._bundle = target_bundle
        self._max_reuses = max_cache_reuses
        self._vis_thr = visual_hamming_threshold
        self._enable_equiv_cache = enable_equiv_cache
        self._enable_inspector_synth = enable_inspector_synthesis
        self._refiner = IncrementalInspectorRefiner(screen_w=screen_size[0], screen_h=screen_size[1])

        self.stats = LazyCacheStats()
        self.latest_signal: ArkUIRuntimeSignal | None = None
        self._last_exact_tx: str = ""
        self._last_raw_json: str = ""
        self._cache: dict[str, list[_CacheEntry]] = {}

    def _record_signal(self, sig: ArkUIRuntimeSignal) -> None:
        self.latest_signal = sig
        if sig.router_top:
            self.stats.unique_routes.add(sig.router_top)
        if sig.normalized_nav:
            self.stats.unique_navs.add("|".join(sig.normalized_nav))
        if sig.overlay_sheets or sig.overlay_modals or sig.overlay_masks:
            self.stats.unique_overlays.add(sig.overlay_key)

    def dump_layout(self) -> ShellResult:
        self.stats.total_dump_calls += 1

        # Tier 1: Lightweight ArkUI declarative runtime probe (~130ms, ~2.7KB)
        t0 = time.perf_counter()
        sig = self._probe.probe(self._bundle, include_visual=False)
        self.stats.probe_ms_total += (time.perf_counter() - t0) * 1000.0

        if sig is not None:
            self._record_signal(sig)

            # Fast-Path L0: Consecutive exact transactionFlags + UINodeCount + route + overlay unchanged (~110ms)
            if (
                sig.in_foreground
                and sig.tx_flags
                and sig.ui_node_count is not None
                and sig.exact_tx_fingerprint == self._last_exact_tx
                and self._last_raw_json
            ):
                self.stats.hits_consecutive_tx += 1
                return ShellResult(exit_code=0, output=self._last_raw_json)

            # Fast-Path L1: Direct Incremental ArkUI Inspector Synthesis (~72ms -inspector -> refined canonical tree)
            # Eliminates BOTH cold-miss uitest latency (~935ms) AND stale-coordinate cache issues!
            if (
                self._enable_inspector_synth
                and sig.in_foreground
                and sig.win_id is not None
                and hasattr(self._probe, "fetch_inspector_raw")
            ):
                ti0 = time.perf_counter()
                insp_raw = self._probe.fetch_inspector_raw(self._bundle, sig.win_id)
                refined_doc, inter_cnt = (
                    self._refiner.synthesize(insp_raw, self._bundle, sig) if insp_raw else (None, 0)
                )
                self.stats.visual_ms_total += (time.perf_counter() - ti0) * 1000.0
                if refined_doc is not None and inter_cnt > 0:
                    self.stats.hits_inspector_synth += 1
                    out_json = json.dumps(refined_doc, separators=(",", ":"), ensure_ascii=False)
                    self._last_exact_tx = sig.exact_tx_fingerprint
                    self._last_raw_json = out_json
                    return ShellResult(exit_code=0, output=out_json)

            # Fast-Path L1b (when probe has no fetch_inspector_raw, e.g. custom visual probe): Equiv-class cache
            if (
                self._enable_equiv_cache
                and not (self._enable_inspector_synth and hasattr(self._probe, "fetch_inspector_raw"))
                and sig.in_foreground
                and sig.ui_node_count is not None
                and sig.cache_bucket_key in self._cache
            ):
                entries = self._cache[sig.cache_bucket_key]
                eligible = [e for e in entries if e.reuses < self._max_reuses]
                if eligible and hasattr(self._probe, "capture_dhash"):
                    tv0 = time.perf_counter()
                    cur_guard = self._probe.capture_dhash()
                    self.stats.visual_ms_total += (time.perf_counter() - tv0) * 1000.0
                    if cur_guard:
                        for entry in eligible:
                            if entry.dhash and hamming64(entry.dhash, cur_guard) <= self._vis_thr:
                                entry.reuses += 1
                                self.stats.hits_equiv_cache += 1
                                updated_sig = ArkUIRuntimeSignal(
                                    win_id=sig.win_id,
                                    in_foreground=sig.in_foreground,
                                    router_stack=sig.router_stack,
                                    nav_destinations=sig.nav_destinations,
                                    overlay_sheets=sig.overlay_sheets,
                                    overlay_modals=sig.overlay_modals,
                                    overlay_masks=sig.overlay_masks,
                                    ui_node_count=sig.ui_node_count,
                                    tx_flags=sig.tx_flags,
                                    vsync_id=sig.vsync_id,
                                    frame_dhash=cur_guard,
                                )
                                self._record_signal(updated_sig)
                                self._last_exact_tx = updated_sig.exact_tx_fingerprint
                                self._last_raw_json = _inject_runtime_json(entry.raw_json, updated_sig)
                                return ShellResult(exit_code=0, output=self._last_raw_json)

        # Fallback L2: Full uitest dumpLayout ONLY for non-foreground / system dialogs / opaque Flutter surfaces
        # (Zero redundant -inspector call after uitest!)
        self.stats.full_uitest_dumps += 1
        td0 = time.perf_counter()
        res = self._inner.dump_layout()
        self.stats.full_dump_ms_total += (time.perf_counter() - td0) * 1000.0

        if res.exit_code == 0 and res.output and sig is not None:
            cur_guard = sig.frame_dhash
            if (
                not cur_guard
                and self._enable_equiv_cache
                and not (self._enable_inspector_synth and hasattr(self._probe, "fetch_inspector_raw"))
                and hasattr(self._probe, "capture_dhash")
            ):
                tv0 = time.perf_counter()
                cur_guard = self._probe.capture_dhash()
                self.stats.visual_ms_total += (time.perf_counter() - tv0) * 1000.0
            full_sig = ArkUIRuntimeSignal(
                win_id=sig.win_id,
                in_foreground=sig.in_foreground,
                router_stack=sig.router_stack,
                nav_destinations=sig.nav_destinations,
                overlay_sheets=sig.overlay_sheets,
                overlay_modals=sig.overlay_modals,
                overlay_masks=sig.overlay_masks,
                ui_node_count=sig.ui_node_count,
                tx_flags=sig.tx_flags,
                vsync_id=sig.vsync_id,
                frame_dhash=cur_guard,
            )
            self._record_signal(full_sig)
            enriched = _inject_runtime_json(res.output, full_sig)
            self._last_exact_tx = full_sig.exact_tx_fingerprint
            self._last_raw_json = enriched
            if full_sig.in_foreground and full_sig.ui_node_count is not None:
                bucket = self._cache.setdefault(full_sig.cache_bucket_key, [])
                bucket.append(_CacheEntry(raw_json=res.output, dhash=cur_guard, reuses=0))
                if len(bucket) > 6:
                    del bucket[0]
            return ShellResult(exit_code=0, output=enriched)

        return res

    # ---- Delegate all other SemanticDevice methods transparently ----

    def capabilities(self) -> DeviceCapabilities:
        return self._inner.capabilities()

    def shell(self, command: str, *, timeout_s: float = 30.0) -> ShellResult:
        return self._inner.shell(command, timeout_s=timeout_s)

    def install_package(self, path: Path, *, timeout_s: float = 300.0) -> InstallResult:
        return self._inner.install_package(path, timeout_s=timeout_s)

    def uninstall_package(self, bundle: str) -> ShellResult:
        return self._inner.uninstall_package(bundle)

    def start_ability(self, bundle: str, ability: str, module: str = "") -> ShellResult:
        self._last_exact_tx = ""
        return self._inner.start_ability(bundle, ability, module)

    def force_stop(self, bundle: str) -> ShellResult:
        self._last_exact_tx = ""
        return self._inner.force_stop(bundle)

    def clear_app_data(self, bundle: str) -> ShellResult:
        self._last_exact_tx = ""
        self._cache.clear()
        return self._inner.clear_app_data(bundle)

    def dispatch_intent(self, spec: IntentCommandSpec) -> ShellResult:
        self._last_exact_tx = ""
        return self._inner.dispatch_intent(spec)

    def perform_input(self, action: InputAction) -> ShellResult:
        return self._inner.perform_input(action)

    def capture_screenshot(self, path: Path | None = None) -> bytes:
        return self._inner.capture_screenshot(path)

    def read_hilog(self, max_lines: int = 0) -> ShellResult:
        return self._inner.read_hilog(max_lines)

    def list_crash_files(self) -> ShellResult:
        return self._inner.list_crash_files()

    def read_crash_file(self, name: str) -> ShellResult:
        return self._inner.read_crash_file(name)

    def dump_bundle(self, bundle: str) -> ShellResult:
        return self._inner.dump_bundle(bundle)

    def list_processes(self) -> ShellResult:
        return self._inner.list_processes()

    def dump_windows(self) -> ShellResult:
        return self._inner.dump_windows()

    def dump_common_events(self) -> ShellResult:
        return self._inner.dump_common_events()

    def push_file(self, path: Path, remote: str, *, timeout_s: float = 120.0) -> None:
        return self._inner.push_file(path, remote, timeout_s=timeout_s)

    def pull_file(self, remote: str, path: Path, *, timeout_s: float = 120.0) -> None:
        return self._inner.pull_file(remote, path, timeout_s=timeout_s)

    def bind_reverse_port(self, device_port: int, host_port: int) -> bool:
        return self._inner.bind_reverse_port(device_port, host_port)

    def wake_and_unlock(self) -> ShellResult:
        return self._inner.wake_and_unlock()

    def device_clock(self) -> ShellResult:
        return self._inner.device_clock()
