"""Unit tests for arkui-gui-model (zero device/HDC dependencies, FakeDevice-compatible)."""

from __future__ import annotations

import json
import pytest

from testing_core import FakeDevice, LayoutNode, LayoutTree, ShellResult
from arkui_model import (
    ArkUIObservingDevice,
    ArkUIRouterPage,
    ArkUIRuntimeSignal,
    build_scene,
    build_scene_from_dict,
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
                }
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


def test_runtime_parsers():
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
    assert pages[-1].full_path == "pages/Detail"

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
    assert cnt == 5064
    assert tx == "[19301,28]"
    assert vsync == 2523
    assert len(dests) == 2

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


def test_bounds_and_list_item_invariance():
    doc1 = _sample_arkui_doc(item_texts=("Item 1", "Item 2"), bounds_shift=0)
    doc2 = _sample_arkui_doc(item_texts=("Item 99", "Item 100", "Item 101"), bounds_shift=45)
    s1 = build_scene_from_dict(doc1, "com.example.demo")
    s2 = build_scene_from_dict(doc2, "com.example.demo")
    assert s1.equivalence_id == s2.equivalence_id
    assert s1.structural_hash == s2.structural_hash


def test_checked_and_nav_and_sheet_distinction():
    doc_base = _sample_arkui_doc(checked=False, with_sheet=False)
    doc_checked = _sample_arkui_doc(checked=True, with_sheet=False)
    doc_sheet = _sample_arkui_doc(checked=False, with_sheet=True)

    s_base = build_scene_from_dict(doc_base, "com.example.demo")
    s_checked = build_scene_from_dict(doc_checked, "com.example.demo")
    s_sheet = build_scene_from_dict(doc_sheet, "com.example.demo")

    # Toggle state must not alias
    assert s_base.equivalence_id != s_checked.equivalence_id
    # BindSheet modal must scope and not alias
    assert s_sheet.modal_type == "BindSheet"
    assert s_base.equivalence_id != s_sheet.equivalence_id
    # ArkUI `key` bridged to widget_id and List scroll axis inferred
    toggle = next(w for w in s_base.widgets if w.widget_type == "Toggle")
    assert toggle.widget_id == "dark_mode_switch"
    lst = next(w for w in s_base.widgets if w.widget_type == "List")
    assert lst.scroll_axis == "vertical"

    # NavDestination change must not alias even with identical uitest tree
    rt1 = ArkUIRuntimeSignal(
        win_id=64,
        router_stack=(ArkUIRouterPage(1, "Index", "pages/"),),
        nav_destinations=("| [/]{ NavBar Visible? \"Yes\", Count: 100 }",),
    )
    rt2 = ArkUIRuntimeSignal(
        win_id=64,
        router_stack=(ArkUIRouterPage(1, "Index", "pages/"),),
        nav_destinations=(
            "| [/]{ NavBar Visible? \"No\", Count: 100 }",
            "| [Detail]{ Visible? \"Yes\", Count: 80 }",
        ),
    )
    assert build_scene_from_dict(doc_base, "com.example.demo", rt1).equivalence_id != build_scene_from_dict(
        doc_base, "com.example.demo", rt2
    ).equivalence_id


def test_two_tier_lazy_observing_device():
    doc_json = json.dumps(_sample_arkui_doc())

    class _StubInner:
        def __init__(self):
            self.dump_calls = 0

        def dump_layout(self) -> ShellResult:
            self.dump_calls += 1
            return ShellResult(exit_code=0, output=doc_json)

    class _StubProbe:
        def __init__(self):
            self.signals = [
                ArkUIRuntimeSignal(win_id=64, ui_node_count=100, tx_flags="[1,1]", frame_dhash="0000000000000000"),
                # Consecutive exact tx hit -> must skip dump_layout
                ArkUIRuntimeSignal(win_id=64, ui_node_count=100, tx_flags="[1,1]", frame_dhash="0000000000000000"),
                # New state -> miss -> full dump
                ArkUIRuntimeSignal(win_id=64, ui_node_count=150, tx_flags="[1,2]", frame_dhash="ffffffffffffffff"),
                # Return to first state (different tx_flags, same bucket + matching dhash) -> equiv cache hit!
                ArkUIRuntimeSignal(win_id=64, ui_node_count=100, tx_flags="[1,3]", frame_dhash="0000000000000001"),
            ]
            self.idx = 0
            self.dhashes = ["0000000000000000", "ffffffffffffffff", "0000000000000001"]
            self.d_idx = 0

        def probe(self, target_bundle: str, *, include_visual: bool = False):
            s = self.signals[self.idx]
            self.idx += 1
            return s

        def capture_dhash(self) -> str:
            d = self.dhashes[min(self.d_idx, len(self.dhashes) - 1)]
            self.d_idx += 1
            return d

    inner = _StubInner()
    probe = _StubProbe()
    obs_dev = ArkUIObservingDevice(inner, probe, "com.example.demo")

    r1 = obs_dev.dump_layout()
    r2 = obs_dev.dump_layout()
    r3 = obs_dev.dump_layout()
    r4 = obs_dev.dump_layout()

    assert inner.dump_calls == 2  # 4 calls -> only 2 full uitest dumps!
    assert obs_dev.stats.hits_consecutive_tx == 1
    assert obs_dev.stats.hits_equiv_cache == 1
    assert obs_dev.stats.full_uitest_dumps == 2
    assert "__arkui_runtime__" in r1.output
    assert "__arkui_runtime__" in r4.output
    assert hamming64("0000000000000000", "0000000000000001") == 1
    assert normalize_text("Time 12:34:56 (99 items)") == "Time #:#:# (# items)"
