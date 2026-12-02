#!/usr/bin/env python3
"""Minimal Self-Contained PoC: Existing Android-Style GUI Modeling Failures vs. arkui-gui-model (P1 + P2).

Demonstrates in <1s locally (no emulator required):
  Part 1 (P1 — Product Abstract Interpretation α_ArkUI = R × O × S with ∇_repeat):
    Compares classic Android Widget-Tree Hash + adapted HarmonyOS tool hashers against P1 on
    4 canonical ArkUI scenarios:
      S1. Scroll / Bounds Shift + List Multiplicity + Clock Jitter  -> Existing: FALSE SPLIT (Explosion) | P1: MERGE
      S2. Single-Ability NavDestination Push (same EntryAbility)    -> Existing: FALSE MERGE (Aliasing)  | P1: SPLIT
      S3. Same Top Page, Different Router Back-Stack                -> Existing: FALSE MERGE (Aliasing)  | P1: SPLIT
      S4. BindSheet Modal + Toggle Inside Clickable ListItem        -> Existing: BAILOUT / ALIASING      | P1: SPLIT

  Part 2 (P2 — Demand-Driven Memoized Observation O_lazy & 2x2 Ablation):
    Runs all 4 orthogonal arms via `configure_observation(semantic_equivalence, lazy_observation)`
    on a 20-step simulated ArkUI trace with hwNPU-calibrated channel latencies:
      - uitest dumpLayout: 935 ms
      - P2-Only single-RPC -inspector: 88 ms
      - P1+P2 single-RPC fused (-frontend/-navigation/-overlay/-inspector): 190 ms
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for sub in ("harmony-device-kit", "arkui-gui-model"):
    p = str(ROOT / sub)
    if p not in sys.path:
        sys.path.insert(0, p)

from testing_core import ShellResult
from arkui_model import (
    ArkUIRouterPage,
    ArkUIRuntimeSignal,
    alpha_arkui,
    configure_observation,
)

BUNDLE = "com.legado.app"


# -------------------- Synthetic Realistic ArkUI Fixtures --------------------

def make_uitest_doc(
    *,
    clock: str = "12:01",
    items: tuple[str, ...] = ("Chapter 1", "Chapter 2"),
    bounds_dy: int = 0,
    item0_checked: bool = False,
    with_bindsheet: bool = False,
) -> dict:
    list_nodes = [
        {
            "attributes": {
                "type": "ListItem",
                "bundleName": BUNDLE,
                "bounds": f"[0,{220 + i * 110 + bounds_dy}][1080,{330 + i * 110 + bounds_dy}]",
                "clickable": "true",
            },
            "children": [
                {
                    "attributes": {
                        "type": "Text",
                        "bundleName": BUNDLE,
                        "text": title,
                        "bounds": f"[32,{240 + i * 110 + bounds_dy}][700,{300 + i * 110 + bounds_dy}]",
                    },
                    "children": [],
                },
                {
                    "attributes": {
                        "type": "Checkbox",
                        "bundleName": BUNDLE,
                        "checkable": "true",
                        "checked": "true" if (i == 0 and item0_checked) else "false",
                        "clickable": "true",
                        "bounds": f"[920,{240 + i * 110 + bounds_dy}][1000,{300 + i * 110 + bounds_dy}]",
                    },
                    "children": [],
                },
            ],
        }
        for i, title in enumerate(items)
    ]
    children = [
        {
            "attributes": {
                "type": "WindowScene",
                "bundleName": BUNDLE,
                "abilityName": "EntryAbility",
                "pagePath": "pages/Index",
                "focused": "true",
                "bounds": "[0,0][1080,2340]",
            },
            "children": [
                {
                    "attributes": {
                        "type": "Text",
                        "bundleName": BUNDLE,
                        "text": f"Updated {clock}",
                        "bounds": "[40,120][400,180]",
                    },
                    "children": [],
                },
                {
                    "attributes": {
                        "type": "List",
                        "bundleName": BUNDLE,
                        "scrollable": "true",
                        "bounds": "[0,200][1080,2200]",
                    },
                    "children": list_nodes,
                },
            ],
        }
    ]
    if with_bindsheet:
        children.append(
            {
                "attributes": {
                    "type": "BindSheet",
                    "bundleName": BUNDLE,
                    "bounds": "[0,1300][1080,2340]",
                },
                "children": [
                    {
                        "attributes": {
                            "type": "Button",
                            "bundleName": BUNDLE,
                            "key": "sheet_confirm",
                            "text": "Download",
                            "clickable": "true",
                            "bounds": "[80,1900][1000,2060]",
                        },
                        "children": [],
                    }
                ],
            }
        )
    return {"attributes": {"type": "root"}, "children": children}


def make_inspector_raw(tx_seq: int, nav_name: str, with_sheet: bool = False) -> str:
    sheet_block = ""
    if with_sheet:
        sheet_block = """
    |-> BindSheet childSize:1
      | ID: 90
      | visible: 1
      | left: 0
      | top: 1300
      | width: 1080
      | height: 1040
      |-> Button childSize:0
        | ID: 91
        | compid: sheet_confirm
        | text: Download
        | visible: 1
        | clickable: 1
        | enabled: 1
        | left: 80
        | top: 1900
        | width: 920
        | height: 160
"""
    return f"""
bundleName:{BUNDLE}
moduleName:entry
 transactionFlags: [19301,{tx_seq}]
 UINodeCount:128
  |-> root childSize:1
    | ID: 1
    | visible: 1
    | left: 0
    | top: 0
    | width: 1080
    | height: 2340
    |-> Navigation childSize:1
      | ID: 2
      | visible: 1
      | left: 0
      | top: 100
      | width: 1080
      | height: 2240
      |-> Button childSize:0
        | ID: 10
        | compid: nav_{nav_name}
        | text: {nav_name}
        | visible: 1
        | clickable: 1
        | enabled: 1
        | left: 60
        | top: 240
        | width: 400
        | height: 100
{sheet_block}
"""


# -------------------- Existing Android-Style Baseline Hasher --------------------

def android_widget_tree_hash(doc: dict) -> str:
    """Typical Android-adapted Widget-Tree Hash: abilityName + sorted(type|id|text|bounds)."""
    tokens: list[str] = []
    ability = "EntryAbility"

    def walk(node: dict) -> None:
        nonlocal ability
        attrs = node.get("attributes") or {}
        if attrs.get("abilityName"):
            ability = str(attrs["abilityName"])
        tokens.append(f"{attrs.get('type','')}|{attrs.get('id','')}|{attrs.get('text','')}|{attrs.get('bounds','')}")
        for ch in node.get("children") or []:
            walk(ch)

    walk(doc)
    return hashlib.sha1(f"{ability}||{'|'.join(sorted(tokens))}".encode()).hexdigest()[:12]


def android_activity_only_hash(doc: dict) -> str:
    """Typical Android Activity/pagePath bucket (used by Fastbot2/AHATest/Sapienz screen tokens)."""
    pages: set[str] = set()
    abilities: set[str] = set()

    def walk(node: dict) -> None:
        attrs = node.get("attributes") or {}
        if attrs.get("pagePath"):
            pages.add(str(attrs["pagePath"]))
        if attrs.get("abilityName"):
            abilities.add(str(attrs["abilityName"]))
        for ch in node.get("children") or []:
            walk(ch)

    walk(doc)
    return f"{sorted(abilities)}:{sorted(pages)}"


# -------------------- Part 1: Semantic Modeling Comparison (P1) --------------------

def run_part1_p1_poc() -> None:
    print("=" * 88)
    print("PART 1 — P1 (Product Abstract Interpretation α_ArkUI = R × O × S with ∇_repeat)")
    print("=" * 88)

    rt_home = ArkUIRuntimeSignal(
        win_id=64,
        router_stack=(ArkUIRouterPage(1, "Index", "pages/"),),
        nav_destinations=('| [/]{ NavBar Visible? "Yes", Count: 120 }',),
    )
    rt_nav_detail = ArkUIRuntimeSignal(
        win_id=64,
        router_stack=(ArkUIRouterPage(1, "Index", "pages/"),),
        nav_destinations=(
            '| [/]{ NavBar Visible? "No", Count: 120 }',
            '| [BookDetail]{ Visible? "Yes", Count: 85 }',
        ),
    )
    rt_stack_a = ArkUIRuntimeSignal(
        win_id=64,
        router_stack=(ArkUIRouterPage(1, "Index", "pages/"), ArkUIRouterPage(2, "Reader", "pages/")),
    )
    rt_stack_b = ArkUIRuntimeSignal(
        win_id=64,
        router_stack=(
            ArkUIRouterPage(1, "Index", "pages/"),
            ArkUIRouterPage(2, "Search", "pages/"),
            ArkUIRouterPage(3, "Reader", "pages/"),
        ),
    )
    rt_sheet = ArkUIRuntimeSignal(
        win_id=64,
        router_stack=(ArkUIRouterPage(1, "Index", "pages/"),),
        nav_destinations=('| [/]{ NavBar Visible? "Yes", Count: 120 }',),
        overlay_sheets=1,
    )

    doc_base = make_uitest_doc(clock="12:01", items=("Chapter 1", "Chapter 2"), bounds_dy=0)
    doc_scrolled = make_uitest_doc(clock="12:02", items=("Chapter 10", "Chapter 11", "Chapter 12", "Chapter 13"), bounds_dy=45)
    doc_item_checked = make_uitest_doc(clock="12:01", items=("Chapter 1", "Chapter 2"), item0_checked=True)
    doc_sheet = make_uitest_doc(clock="12:01", items=("Chapter 1", "Chapter 2"), with_bindsheet=True)

    scenarios = [
        ("S1: Scroll+ListLen+Clock (Expect SAME)", doc_base, rt_home, doc_scrolled, rt_home, False),
        ("S2: NavDestination Push  (Expect DIFF)", doc_base, rt_home, doc_base, rt_nav_detail, True),
        ("S3: Router Back-Stack    (Expect DIFF)", doc_base, rt_stack_a, doc_base, rt_stack_b, True),
        ("S4a: BindSheet Overlay   (Expect DIFF)", doc_base, rt_home, doc_sheet, rt_sheet, True),
        ("S4b: Toggle in ListItem  (Expect DIFF)", doc_base, rt_home, doc_item_checked, rt_home, True),
    ]

    print(f"{'Scenario':40s} | {'Android Tree':14s} | {'Activity/Page':14s} | {'Ours (P1 α_ArkUI)':18s}")
    print("-" * 96)
    p1_ok = 0
    base_ok = 0
    for name, d1, r1, d2, r2, expect_diff in scenarios:
        a_diff = android_widget_tree_hash(d1) != android_widget_tree_hash(d2)
        act_diff = android_activity_only_hash(d1) != android_activity_only_hash(d2)
        p1_diff = alpha_arkui(d1, BUNDLE, r1).abstract_key != alpha_arkui(d2, BUNDLE, r2).abstract_key

        def fmt(pred: bool) -> str:
            if pred == expect_diff:
                return "PASS"
            return "EXPLOSION(FP)" if pred else "ALIASING(FN)"

        if a_diff == expect_diff:
            base_ok += 1
        if p1_diff == expect_diff:
            p1_ok += 1
        print(f"{name:40s} | {fmt(a_diff):14s} | {fmt(act_diff):14s} | {fmt(p1_diff):18s}")

    print(f"\nAccuracy on ArkUI semantic invariants: Android Tree = {base_ok}/5, Ours (P1) = {p1_ok}/5\n")


# -------------------- Part 2: Demand-Driven Observation & 2x2 Ablation (P2) --------------------

def run_part2_2x2_ablation_poc() -> None:
    print("=" * 88)
    print("PART 2 — P2 (Demand-Driven Observation O_lazy) & 2x2 Ablation (20-Step ArkUI Trace)")
    print("=" * 88)

    # 20-step trace: mix of NavDestination pushes, BindSheet opens, no-op clicks (same txFlags), and revisits
    trace_steps = [
        # (tx_seq, nav_name, with_sheet)
        (1, "Bookshelf", False),
        (1, "Bookshelf", False),   # no-op tap -> L0 exact txFlags hit
        (2, "BookDetail", False),  # NavDestination push
        (2, "BookDetail", False),  # no-op
        (3, "BookDetail", True),   # BindSheet opened
        (4, "Reader", False),      # NavDestination push
        (4, "Reader", False),      # no-op
        (5, "Search", False),      # NavDestination push
        (6, "Bookshelf", False),   # back to Bookshelf
        (6, "Bookshelf", False),   # no-op
        (7, "Explore", False),     # NavDestination push
        (8, "Explore", True),      # BindSheet opened
        (8, "Explore", True),      # no-op
        (9, "SourceMgr", False),   # NavDestination push
        (10, "Settings", False),   # NavDestination push
        (10, "Settings", False),   # no-op
        (11, "About", False),      # NavDestination push
        (12, "Bookshelf", False),  # back
        (13, "BookDetail", False), # revisit
        (13, "BookDetail", False), # no-op
    ]

    # Calibrated hwNPU channel costs (ms) from our 594-snapshot pre-experiment
    UITEST_MS = 935.2
    PROBE_RUNTIME_MS = 131.6
    PROBE_P2_INSP_MS = 87.9
    PROBE_P1P2_FUSED_MS = 190.0

    doc_json = json.dumps(make_uitest_doc())

    class _SimDevice:
        def __init__(self):
            self.uitest_calls = 0

        def dump_layout(self) -> ShellResult:
            self.uitest_calls += 1
            return ShellResult(exit_code=0, output=doc_json)

    class _SimProbe:
        def __init__(self):
            self.step = 0
            self.runtime_rpcs = 0
            self.p2_rpcs = 0
            self.p1p2_rpcs = 0

        def _sig(self, idx: int, include_runtime: bool) -> ArkUIRuntimeSignal:
            tx, nav, sheet = trace_steps[idx]
            return ArkUIRuntimeSignal(
                win_id=64,
                in_foreground=True,
                router_stack=(ArkUIRouterPage(1, "Index", "pages/"),) if include_runtime else (),
                nav_destinations=(f'| [{nav}]{{ Visible? "Yes" }}',) if include_runtime else (),
                overlay_sheets=(1 if sheet else 0) if include_runtime else 0,
                ui_node_count=128,
                tx_flags=f"[19301,{tx}]",
            )

        def probe(self, target_bundle: str, *, include_visual: bool = False):
            self.runtime_rpcs += 1
            return self._sig(self.step, include_runtime=True)

        def probe_fused(self, target_bundle: str, *, include_runtime: bool = True, include_inspector: bool = True):
            if include_runtime:
                self.p1p2_rpcs += 1
            else:
                self.p2_rpcs += 1
            tx, nav, sheet = trace_steps[self.step]
            return self._sig(self.step, include_runtime=include_runtime), make_inspector_raw(tx, nav, sheet)

    arms = [
        ("Baseline", False, False),
        ("P1-Only ", True, False),
        ("P2-Only ", False, True),
        ("P1 + P2 ", True, True),
    ]

    print(f"{'Arm':10s} | {'uitest':>6s} | {'FastPath':>8s} | {'Sim ms/step':>11s} | {'Speedup':>7s} | {'Routes Found':>12s} | {'Role'}")
    print("-" * 96)
    for name, sem, lazy in arms:
        dev = _SimDevice()
        probe = _SimProbe()
        obs = configure_observation(dev, probe if (sem or lazy) else None, BUNDLE, semantic_equivalence=sem, lazy_observation=lazy)

        observed_routes: set[str] = set()
        for idx in range(len(trace_steps)):
            probe.step = idx
            res = obs.dump_layout()
            doc = json.loads(res.output)
            if sem:
                observed_routes.add(alpha_arkui(doc, BUNDLE).route_key)
            else:
                observed_routes.add(android_activity_only_hash(doc))

        n = len(trace_steps)
        total_ms = (
            dev.uitest_calls * UITEST_MS
            + probe.runtime_rpcs * PROBE_RUNTIME_MS
            + probe.p2_rpcs * PROBE_P2_INSP_MS
            + probe.p1p2_rpcs * PROBE_P1P2_FUSED_MS
        )
        avg_ms = total_ms / n
        speedup = UITEST_MS / avg_ms
        fast_pct = (obs.stats.fast_path_rate * 100.0) if hasattr(obs, "stats") else 0.0
        role = {
            "Baseline": "Slow + blind to NavDestination/BindSheet",
            "P1-Only ": f"Full semantic accuracy ({len(observed_routes)} routes), still slow",
            "P2-Only ": "10.6x faster, but blind to ArkUI routes (1 route)",
            "P1 + P2 ": f"4.9x faster AND full semantic accuracy ({len(observed_routes)} routes!)",
        }[name]
        print(f"{name:10s} | {dev.uitest_calls:6d} | {fast_pct:7.1f}% | {avg_ms:9.1f}ms | {speedup:6.2f}x | {len(observed_routes):12d} | {role}")


if __name__ == "__main__":
    run_part1_p1_poc()
    run_part2_2x2_ablation_poc()
