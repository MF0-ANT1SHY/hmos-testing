"""Unit tests for arkui-gui-model (Algorithms 1-3, formal P1 abstract interpretation & P2 demand-driven observation)."""

from __future__ import annotations

import json

from testing_core import ShellResult
from arkui_model import (
    ArkUIObservingDevice,
    ArkUIRouterPage,
    ArkUIRuntimeSignal,
    IncrementalInspectorRefiner,
    alpha_arkui,
    build_scene_from_dict,
    configure_observation,
    hamming64,
    normalize_text,
    parse_frontend,
    parse_navigation,
    parse_overlay,
    parse_windows_for_bundle,
)


def _sample_arkui_doc(
    *,
    bundle: str = "com.example.demo",
    page: str = "pages/Index",
    item_texts: tuple[str, ...] = ("Item 1", "Item 2"),
    checked: bool = False,
    item_toggle_checked: bool = False,
    with_sheet: bool = False,
    bounds_shift: int = 0,
) -> dict:
    list_children = [
        {
            "attributes": {
                "type": "ListItem",
                "bundleName": bundle,
                "bounds": f"[0,{200 + i * 120 + bounds_shift}][1080,{320 + i * 120 + bounds_shift}]",
                "clickable": "true",
            },
            "children": [
                {
                    "attributes": {
                        "type": "Text",
                        "bundleName": bundle,
                        "text": txt,
                        "bounds": f"[20,{220 + i * 120 + bounds_shift}][400,{280 + i * 120 + bounds_shift}]",
                    },
                    "children": [],
                },
                {
                    "attributes": {
                        "type": "Checkbox",
                        "bundleName": bundle,
                        "checkable": "true",
                        "checked": "true" if (i == 0 and item_toggle_checked) else "false",
                        "clickable": "true",
                        "bounds": f"[900,{220 + i * 120 + bounds_shift}][980,{280 + i * 120 + bounds_shift}]",
                    },
                    "children": [],
                },
            ],
        }
        for i, txt in enumerate(item_texts)
    ]
    children = [
        {
            "attributes": {
                "type": "WindowScene",
                "bundleName": bundle,
                "pagePath": page,
                "abilityName": "EntryAbility",
                "focused": "true",
                "bounds": "[0,0][1080,2340]",
            },
            "children": [
                {
                    "attributes": {
                        "type": "Toggle",
                        "bundleName": bundle,
                        "key": "dark_mode_switch",
                        "checkable": "true",
                        "checked": "true" if checked else "false",
                        "clickable": "true",
                        "bounds": f"[800,{100 + bounds_shift}][950,{160 + bounds_shift}]",
                    },
                    "children": [],
                },
                {
                    "attributes": {
                        "type": "List",
                        "bundleName": bundle,
                        "scrollable": "true",
                        "bounds": "[0,200][1080,2000]",
                    },
                    "children": list_children,
                },
            ],
        }
    ]
    if with_sheet:
        children.append(
            {
                "attributes": {
                    "type": "BindSheet",
                    "bundleName": bundle,
                    "bounds": "[0,1200][1080,2340]",
                },
                "children": [
                    {
                        "attributes": {
                            "type": "Button",
                            "bundleName": bundle,
                            "text": "Confirm",
                            "clickable": "true",
                            "bounds": "[100,1900][980,2050]",
                        },
                        "children": [],
                    }
                ],
            }
        )
    return {"attributes": {"type": "root"}, "children": children}


_SAMPLE_INSPECTOR = """
bundleName:com.example.demo
moduleName:entry
 transactionFlags: [100,1]
 UINodeCount:42
  |-> root childSize:1
    | ID: 1
    | visible: 1
    | left: 0
    | top: 0
    | width: 1080
    | height: 2340
    |-> Column childSize:2
      | ID: 2
      | visible: 1
      | left: 0
      | top: 100
      | width: 1080
      | height: 2000
      |-> Button childSize:0
        | ID: 3
        | compid: btn_go
        | text: Go
        | visible: 1
        | clickable: 1
        | enabled: 1
        | left: 100
        | top: 300
        | width: 300
        | height: 120
"""


def test_runtime_parsers_and_full_router_stack_roundtrip():
    win_raw = """
WindowName           DisplayId Pid     WinId Type Mode Flag ZOrd Orientation
SCBDesktop8          0         3446    14    2001 1    0    2    0
pokedex0             0         19301   64    1    1    0    102  0
Focus window: 64
"""
    wid, in_fg = parse_windows_for_bundle(win_raw, "com.github.next.pokedex")
    assert wid == 64
    assert in_fg is True

    fe_raw = """
Router stack size 2
 Page[1], name: Index
  Path: pages/
  Params:
  Components: 130
 Page[2], name: Detail
  Path: pages/
  Params: id=1
  Components: 42
"""
    pages = parse_frontend(fe_raw)
    assert len(pages) == 2
    sig = ArkUIRuntimeSignal(win_id=64, router_stack=pages)
    rt = ArkUIRuntimeSignal.from_dict(sig.to_dict())
    assert rt.router_paths == ("pages/Index", "pages/Detail")

    nav_raw = """
 transactionFlags: [19301,28]
 last vsyncId: 2523
 UINodeCount:5064
Navigation number: 1
|-> Navigation ID: 5, Depth: 5, Mode: "AUTO(STACK)", NavDestinations:
  | [/]{ NavBar Visible? "No", Count: 2602, Depth: 26 }
  | [DetailPage]{ Visible? "Yes", Count: 180, Depth: 12 }
"""
    dests, cnt, tx, vsync = parse_navigation(nav_raw)
    assert cnt == 5064 and tx == "[19301,28]" and vsync == 2523 and len(dests) == 2

    ov_raw = """
----------SheetMapInfo----------
SheetMap:
 Size: 1
----------MaskNodeIdMapInfo----------
MaskNodeIdMap:
 Size: 0
----------ModalListInfo----------
ModalList:
 Size: 2
"""
    assert parse_overlay(ov_raw) == (1, 2, 0)


def test_p1_abstract_interpretation_widen_repeat_and_distinctions():
    # 1. Bounds shift + interchangeable row multiplicity collapse via \nabla_repeat
    doc1 = _sample_arkui_doc(item_texts=("Item 1", "Item 2"), bounds_shift=0)
    doc2 = _sample_arkui_doc(item_texts=("Item 10", "Item 20", "Item 30", "Item 40"), bounds_shift=45)
    s1 = alpha_arkui(doc1, "com.example.demo")
    s2 = alpha_arkui(doc2, "com.example.demo")
    assert s1.abstract_key == s2.abstract_key
    assert s1.equivalence_id == s2.equivalence_id

    # 2. Toggled Checkbox inside a clickable ListItem MUST be distinguished
    doc_item_toggled = _sample_arkui_doc(item_texts=("Item 1", "Item 2"), item_toggle_checked=True)
    s_toggled = alpha_arkui(doc_item_toggled, "com.example.demo")
    assert s1.abstract_key != s_toggled.abstract_key
    assert s1.equivalence_id != s_toggled.equivalence_id

    # 3. Same top page, different Back stack MUST be distinguished
    rt_a = ArkUIRuntimeSignal(
        win_id=64,
        router_stack=(ArkUIRouterPage(1, "Index", "pages/"), ArkUIRouterPage(2, "Detail", "pages/")),
    )
    rt_b = ArkUIRuntimeSignal(
        win_id=64,
        router_stack=(
            ArkUIRouterPage(1, "Index", "pages/"),
            ArkUIRouterPage(2, "Search", "pages/"),
            ArkUIRouterPage(3, "Detail", "pages/"),
        ),
    )
    sa = alpha_arkui(doc1, "com.example.demo", rt_a)
    sb = alpha_arkui(doc1, "com.example.demo", rt_b)
    assert sa.abstract_key != sb.abstract_key
    assert sa.equivalence_id != sb.equivalence_id

    # 4. BindSheet modal scopes cleanly
    s_sheet = alpha_arkui(_sample_arkui_doc(with_sheet=True), "com.example.demo")
    assert s_sheet.modal_type == "BindSheet"
    assert s_sheet.abstract_key != s1.abstract_key


def test_p2_four_ablation_arms_and_opaque_circuit_breaker():
    doc_json = json.dumps(_sample_arkui_doc())

    class _StubInner:
        def __init__(self):
            self.dump_calls = 0

        def dump_layout(self) -> ShellResult:
            self.dump_calls += 1
            return ShellResult(exit_code=0, output=doc_json)

        def start_ability(self, bundle: str, ability: str, module: str = "") -> ShellResult:
            return ShellResult(exit_code=0, output="ok")

    class _StubProbe:
        def __init__(self, insp_seq: list[str], tx_seq: list[str]):
            self.insp_seq = insp_seq
            self.tx_seq = tx_seq
            self.calls = 0

        def probe(self, target_bundle: str, *, include_visual: bool = False):
            i = min(self.calls, len(self.tx_seq) - 1)
            self.calls += 1
            return ArkUIRuntimeSignal(
                win_id=64,
                router_stack=(ArkUIRouterPage(1, "Index", "pages/"),),
                nav_destinations=("| [Feed]{ Visible? \"Yes\" }",),
                ui_node_count=42,
                tx_flags=self.tx_seq[i],
            )

        def probe_fused(self, target_bundle: str, *, include_runtime: bool = True, include_inspector: bool = True):
            i = min(self.calls, len(self.tx_seq) - 1)
            self.calls += 1
            sig = ArkUIRuntimeSignal(
                win_id=64,
                router_stack=(ArkUIRouterPage(1, "Index", "pages/"),) if include_runtime else (),
                nav_destinations=("| [Feed]{ Visible? \"Yes\" }",) if include_runtime else (),
                ui_node_count=42,
                tx_flags=self.tx_seq[i],
            )
            return sig, (self.insp_seq[min(i, len(self.insp_seq) - 1)] if include_inspector else "")

        def invalidate(self, target_bundle: str | None = None) -> None:
            pass

    # Arm 0: Baseline returns inner directly (zero wrapper overhead)
    inner0 = _StubInner()
    assert configure_observation(inner0, None, "com.example.demo", semantic_equivalence=False, lazy_observation=False) is inner0

    # Arm 1: P1-Only runs full uitest + injects __arkui_runtime__
    inner1 = _StubInner()
    obs1 = configure_observation(inner1, _StubProbe([], ["[1,1]"]), "com.example.demo", semantic_equivalence=True, lazy_observation=False)
    r1 = obs1.dump_layout()
    assert inner1.dump_calls == 1 and "__arkui_runtime__" in r1.output

    # Arm 2: P2-Only uses single-RPC -inspector WITHOUT P1 route projection or __arkui_runtime__
    inner2 = _StubInner()
    obs2 = configure_observation(inner2, _StubProbe([_SAMPLE_INSPECTOR], ["[1,1]", "[1,1]"]), "com.example.demo", semantic_equivalence=False, lazy_observation=True)
    r2a = obs2.dump_layout()
    r2b = obs2.dump_layout()
    assert inner2.dump_calls == 0
    assert obs2.stats.hits_inspector_synth == 1
    assert obs2.stats.hits_consecutive_tx == 1
    assert "__arkui_runtime__" not in r2a.output
    assert "#nav=" not in r2a.output

    # Arm 3: P1+P2 uses single-RPC fused runtime + -inspector WITH P1 route projection
    inner3 = _StubInner()
    obs3 = configure_observation(inner3, _StubProbe([_SAMPLE_INSPECTOR], ["[1,1]"]), "com.example.demo", semantic_equivalence=True, lazy_observation=True)
    r3 = obs3.dump_layout()
    assert inner3.dump_calls == 0
    assert "__arkui_runtime__" in r3.output and "#nav=" in r3.output

    # Opaque-surface circuit breaker: 2 empty inspector trees -> bypasses directly to inner.dump_layout()
    inner4 = _StubInner()
    probe4 = _StubProbe(["", "", ""], ["[1,1]", "[1,2]", "[1,3]"])
    obs4 = configure_observation(inner4, probe4, "com.example.demo", semantic_equivalence=True, lazy_observation=True)
    obs4.dump_layout()
    obs4.dump_layout()
    obs4.dump_layout()
    assert inner4.dump_calls == 3
    assert obs4.stats.opaque_bypasses == 1
    assert probe4.calls == 2  # 3rd call bypassed probe completely!
    obs4.start_ability("com.example.demo", "EntryAbility")
    assert obs4._opaque_fallback is False  # invalidated cleanly!
    assert hamming64("0000000000000000", "0000000000000001") == 1
    assert normalize_text("Time 12:34:56 (99 items)") == "Time #:#:# (# items)"
