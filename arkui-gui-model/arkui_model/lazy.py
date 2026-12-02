"""Algorithm 3 (O_lazy): Demand-Driven Memoized ArkUI Observation.

Implements `testing_core.SemanticDevice` with strict 2x2 ablation switches:
  - (semantic_equivalence=False, lazy_observation=False) -> Baseline (returns `inner` directly)
  - (semantic_equivalence=True,  lazy_observation=False) -> P1-Only (full `uitest` + P1 runtime evidence)
  - (semantic_equivalence=False, lazy_observation=True)  -> P2-Only (single-RPC `-inspector` ~88ms, no P1 route/modal refinement)
  - (semantic_equivalence=True,  lazy_observation=True)  -> P1+P2   (single-RPC fused `-frontend/-navigation/-overlay/-inspector` ~190ms)

Hard invariants:
  1. Zero post-dump guard RPCs after a full `uitest dumpLayout`.
  2. Explicit `_invalidate()` on lifecycle/ownership transitions and failed samples.
  3. Opaque-surface circuit breaker (`_opaque_fallback`) so Flutter/XComponent apps bypass
     unprofitable `-inspector` calls directly to `inner.dump_layout()`.
  4. Whole-call entry-to-return wall-clock timing (`total_wall_ms`) in `LazyCacheStats`.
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
from .runtime import ArkUILightweightProbe, ArkUIRuntimeSignal


@dataclass
class LazyCacheStats:
    total_dump_calls: int = 0
    hits_consecutive_tx: int = 0
    hits_inspector_synth: int = 0
    full_uitest_dumps: int = 0
    opaque_bypasses: int = 0
    total_wall_ms: float = 0.0
    probe_ms_total: float = 0.0
    synth_ms_total: float = 0.0
    full_dump_ms_total: float = 0.0
    unique_routes: set[str] = field(default_factory=set)
    unique_navs: set[str] = field(default_factory=set)
    unique_overlays: set[str] = field(default_factory=set)

    @property
    def fast_path_rate(self) -> float:
        if self.total_dump_calls <= 0:
            return 0.0
        return (self.hits_consecutive_tx + self.hits_inspector_synth) / self.total_dump_calls

    @property
    def cache_hit_rate(self) -> float:
        return self.fast_path_rate

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_dump_calls": self.total_dump_calls,
            "hits_consecutive_tx": self.hits_consecutive_tx,
            "hits_inspector_synth": self.hits_inspector_synth,
            "full_uitest_dumps": self.full_uitest_dumps,
            "opaque_bypasses": self.opaque_bypasses,
            "fast_path_rate_pct": round(self.fast_path_rate * 100.0, 1),
            "cache_hit_rate_pct": round(self.fast_path_rate * 100.0, 1),
            "avg_wall_ms": round(self.total_wall_ms / max(self.total_dump_calls, 1), 1),
            "avg_probe_ms": round(self.probe_ms_total / max(self.total_dump_calls, 1), 1),
            "avg_synth_ms": round(self.synth_ms_total / max(self.total_dump_calls, 1), 1),
            "avg_full_dump_ms": round(self.full_dump_ms_total / max(self.full_uitest_dumps, 1), 1),
            "unique_routes": len(self.unique_routes),
            "unique_navs": len(self.unique_navs),
            "unique_overlays": len(self.unique_overlays),
        }


def _inject_runtime_json(raw_json: str, signal: ArkUIRuntimeSignal) -> str:
    """Embed `__arkui_runtime__` into root JSON object (P1 consumer boundary only)."""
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
    """Algorithm 3 (O_lazy): Drop-in `SemanticDevice` with demand-driven observation."""

    def __init__(
        self,
        inner: Any,
        probe: ArkUILightweightProbe,
        target_bundle: str,
        *,
        semantic_equivalence: bool = True,
        lazy_observation: bool = True,
        screen_size: tuple[int, int] = (1080, 2340),
    ) -> None:
        self._inner = inner
        self._probe = probe
        self._bundle = target_bundle
        self._semantic = semantic_equivalence
        self._lazy = lazy_observation
        self._refiner = IncrementalInspectorRefiner(screen_w=screen_size[0], screen_h=screen_size[1])

        self.stats = LazyCacheStats()
        self.latest_signal: ArkUIRuntimeSignal | None = None
        self._last_exact_tx: str = ""
        self._last_raw_json: str = ""
        self._opaque_fallback: bool = False
        self._consecutive_insp_empty: int = 0

    def _invalidate(self) -> None:
        """Explicitly clear cached epoch state on ownership/session transitions or errors."""
        self._last_exact_tx = ""
        self._last_raw_json = ""
        self._opaque_fallback = False
        self._consecutive_insp_empty = 0
        self._refiner.clear_cache()
        if hasattr(self._probe, "invalidate"):
            self._probe.invalidate(self._bundle)

    def _can_serve(self, sig: ArkUIRuntimeSignal | None) -> bool:
        """Explicit eligibility predicate for cheap `-inspector` synthesis."""
        if not self._lazy or self._opaque_fallback:
            return False
        if sig is None or not sig.in_foreground or sig.win_id is None:
            return False
        return True

    def _record_signal(self, sig: ArkUIRuntimeSignal) -> None:
        self.latest_signal = sig
        if sig.router_top:
            self.stats.unique_routes.add(">".join(sig.router_paths) or sig.router_top)
        if sig.normalized_nav:
            self.stats.unique_navs.add("|".join(sig.normalized_nav))
        if sig.overlay_sheets or sig.overlay_modals or sig.overlay_masks:
            self.stats.unique_overlays.add(sig.overlay_key)

    def dump_layout(self) -> ShellResult:
        t_wall0 = time.perf_counter()
        self.stats.total_dump_calls += 1
        try:
            return self._dump_layout_impl()
        finally:
            self.stats.total_wall_ms += (time.perf_counter() - t_wall0) * 1000.0

    def _dump_layout_impl(self) -> ShellResult:
        # ---- Arm (P1=True, P2=False): Full uitest + runtime evidence ----
        if not self._lazy:
            sig: ArkUIRuntimeSignal | None = None
            if self._semantic:
                tp0 = time.perf_counter()
                sig = self._probe.probe(self._bundle, include_visual=False)
                self.stats.probe_ms_total += (time.perf_counter() - tp0) * 1000.0
                if sig is not None:
                    self._record_signal(sig)
            self.stats.full_uitest_dumps += 1
            td0 = time.perf_counter()
            res = self._inner.dump_layout()
            self.stats.full_dump_ms_total += (time.perf_counter() - td0) * 1000.0
            if res.exit_code == 0 and res.output and self._semantic and sig is not None:
                return ShellResult(exit_code=0, output=_inject_runtime_json(res.output, sig))
            return res

        # ---- Opaque-surface circuit breaker (e.g. Flutter XComponent) ----
        if self._opaque_fallback:
            self.stats.opaque_bypasses += 1
            self.stats.full_uitest_dumps += 1
            td0 = time.perf_counter()
            res = self._inner.dump_layout()
            self.stats.full_dump_ms_total += (time.perf_counter() - td0) * 1000.0
            return res

        # ---- Single-RPC Fused Acquisition (P2-Only: -inspector only; P1+P2: runtime + -inspector) ----
        sig = None
        insp_raw = ""
        tp0 = time.perf_counter()
        if hasattr(self._probe, "probe_fused"):
            sig, insp_raw = self._probe.probe_fused(
                self._bundle,
                include_runtime=self._semantic,
                include_inspector=True,
            )
        else:
            sig = self._probe.probe(self._bundle, include_visual=False)
            if sig is not None and self._can_serve(sig) and hasattr(self._probe, "fetch_inspector_raw"):
                insp_raw = self._probe.fetch_inspector_raw(self._bundle, sig.win_id)
        self.stats.probe_ms_total += (time.perf_counter() - tp0) * 1000.0

        if sig is not None:
            self._record_signal(sig)

            # Fast-Path L0: Consecutive exact transactionFlags + UINodeCount + route + overlay unchanged
            if (
                sig.in_foreground
                and sig.tx_flags
                and sig.ui_node_count is not None
                and sig.exact_tx_fingerprint == self._last_exact_tx
                and self._last_raw_json
            ):
                self.stats.hits_consecutive_tx += 1
                return ShellResult(exit_code=0, output=self._last_raw_json)

            # Fast-Path L1: Single-RPC Incremental Inspector Synthesis (no extra RPC!)
            if self._can_serve(sig):
                ts0 = time.perf_counter()
                refined_doc, inter_cnt = (
                    self._refiner.synthesize(
                        insp_raw,
                        self._bundle,
                        sig if self._semantic else None,
                        semantic_refinement=self._semantic,
                    )
                    if insp_raw
                    else (None, 0)
                )
                self.stats.synth_ms_total += (time.perf_counter() - ts0) * 1000.0
                if refined_doc is not None and inter_cnt > 0:
                    self._consecutive_insp_empty = 0
                    self.stats.hits_inspector_synth += 1
                    out_json = json.dumps(refined_doc, separators=(",", ":"), ensure_ascii=False)
                    self._last_exact_tx = sig.exact_tx_fingerprint
                    self._last_raw_json = out_json
                    return ShellResult(exit_code=0, output=out_json)
                # Empty / opaque inspector tree -> trip circuit breaker after 2 consecutive misses
                self._consecutive_insp_empty += 1
                if self._consecutive_insp_empty >= 2:
                    self._opaque_fallback = True
        else:
            self._last_exact_tx = ""
            self._last_raw_json = ""

        # ---- Fallback: Full uitest dumpLayout with ZERO post-dump guard RPCs ----
        self.stats.full_uitest_dumps += 1
        td0 = time.perf_counter()
        res = self._inner.dump_layout()
        self.stats.full_dump_ms_total += (time.perf_counter() - td0) * 1000.0

        if res.exit_code == 0 and res.output and self._semantic and sig is not None:
            enriched = _inject_runtime_json(res.output, sig)
            self._last_exact_tx = sig.exact_tx_fingerprint
            self._last_raw_json = enriched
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
        self._invalidate()
        return self._inner.uninstall_package(bundle)

    def start_ability(self, bundle: str, ability: str, module: str = "") -> ShellResult:
        self._invalidate()
        return self._inner.start_ability(bundle, ability, module)

    def force_stop(self, bundle: str) -> ShellResult:
        self._invalidate()
        return self._inner.force_stop(bundle)

    def clear_app_data(self, bundle: str) -> ShellResult:
        self._invalidate()
        return self._inner.clear_app_data(bundle)

    def dispatch_intent(self, spec: IntentCommandSpec) -> ShellResult:
        self._invalidate()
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


def configure_observation(
    inner: Any,
    probe: ArkUILightweightProbe | None,
    target_bundle: str,
    *,
    semantic_equivalence: bool = True,
    lazy_observation: bool = True,
    screen_size: tuple[int, int] = (1080, 2340),
) -> Any:
    """Algorithm 1 assembly helper: select one of the 4 orthogonal 2x2 ablation arms.

    - (False, False): Baseline — returns `inner` directly (zero wrapper overhead).
    - (True,  False): P1-Only  — full `uitest` + P1 declarative runtime evidence.
    - (False, True):  P2-Only  — single-RPC `-inspector` fast observation without P1 refinement.
    - (True,  True):  P1+P2    — single-RPC fused runtime + `-inspector` + P1 refinement.
    """
    if not semantic_equivalence and not lazy_observation:
        return inner
    if probe is None:
        return inner
    return ArkUIObservingDevice(
        inner,
        probe,
        target_bundle,
        semantic_equivalence=semantic_equivalence,
        lazy_observation=lazy_observation,
        screen_size=screen_size,
    )
