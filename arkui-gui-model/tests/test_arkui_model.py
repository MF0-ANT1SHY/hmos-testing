"""Unit tests for arkui-gui-model (Algorithms 1-3, formal P1 abstract interpretation & P2 demand-driven observation)."""

from __future__ import annotations

import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import Mock

import pytest

from testing_core import InputAction, InputKind, ShellResult
from arkui_model import (
    ArkUIObservingDevice,
    ArkUIRouterPage,
    ArkUIRuntimeSignal,
    IncrementalInspectorRefiner,
    ShellArkUIProbe,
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


def _canvas_doc(page="Index"):
    doc = _sample_arkui_doc(page=page)
    doc["children"][0]["children"] = [
        {"attributes": {"type": "XComponent", "bounds": "[0,0][1080,2340]"}}
    ]
    return doc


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
    projected = json.loads(r3.output)
    assert projected["__arkui_runtime__"]["nav_destinations"]
    assert projected["children"][0]["attributes"]["pagePath"] == "pages/Index"

    # Opaque-surface circuit breaker: One empty inspector tree -> bypasses directly to inner.dump_layout()
    doc_json = json.dumps(_canvas_doc())
    inner4 = _StubInner()
    probe4 = _StubProbe(["", "", ""], ["[1,1]", "[1,2]", "[1,3]"])
    obs4 = configure_observation(inner4, probe4, "com.example.demo", semantic_equivalence=True, lazy_observation=True)
    obs4.dump_layout()
    obs4.dump_layout()
    obs4.dump_layout()
    assert inner4.dump_calls == 3
    assert obs4.stats.opaque_bypasses == 2
    assert probe4.calls == 1
    obs4.start_ability("com.example.demo", "EntryAbility")
    assert obs4._opaque_fallback is None
    assert hamming64("0000000000000000", "0000000000000001") == 1
    assert normalize_text("Time 12:34:56 (99 items)") == "Time #:#:# (# items)"

_BUNDLE = "com.example.demo"
_WMS = """WindowName DisplayId Pid WinId Type Mode Flag ZOrd Orientation
SCBDesktop8 0 3446 14 2001 1 0 2 0
demo0 0 19301 64 1 1 0 102 0
Focus window: 64
"""


@pytest.mark.parametrize("arm,sections", [
    ("p1_only", ("frontend", "navigation", "overlay")),
    ("p2_only", ("inspector",)),
    ("p1_p2", ("frontend", "navigation", "overlay", "inspector")),
])
def test_guest_probe_serializes_one_windows_sections_in_one_rpc(tmp_path, arm, sections):
    hidumper = tmp_path / "hidumper"
    hidumper.write_text("""#!/bin/sh
if [ "$4" = "-a" ]; then echo 'Focus window: 64'; exit; fi
[ "${4% -*}" = '-w 64' ] || exit 1
section=${4##*-}
mkdir "$READY/active" || exit 1
echo "$section" >> "$READY/order"
cat "$FIXTURES/$section"
rmdir "$READY/active"
[ "$FAIL" != "$section" ]
""")
    hidumper.chmod(0o755)
    header = "IsVisible: true\nbundleName: com.example.demo\n"
    outputs = {
        "frontend": header + "Page[1], name: Detail\n Path: pages/\n",
        "navigation": header + "transactionFlags: [9,1]\n UINodeCount:42\n| [Detail]{ Visible? Yes }\n",
        "overlay": header + "SheetMapInfo\n Size: 2\n",
        "inspector": _SAMPLE_INSPECTOR,
    }
    for section, output in outputs.items():
        (tmp_path / section).write_text(output)

    def observe(name, failing_section="", headerless=False):
        ready = tmp_path / name
        ready.mkdir()
        device = Mock()
        device.dump_windows.return_value = ShellResult(0, _WMS)

        def shell(cmd, *, timeout_s):
            proc = subprocess.run(
                ["sh", "-c", cmd],
                env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}",
                     "COUNT": str(len(sections)), "FIXTURES": str(tmp_path),
                     "READY": str(ready), "FAIL": failing_section},
                check=False, capture_output=True, text=True, timeout=timeout_s,
            )
            return ShellResult(proc.returncode, proc.stdout)

        device.shell.side_effect = shell
        probe = ShellArkUIProbe(device)
        if arm == "p1_only":
            signal, inspector = probe.probe(_BUNDLE), ""
        else:
            signal, inspector = probe.probe_fused(_BUNDLE, include_runtime=arm == "p1_p2")
        device.shell.assert_called_once()
        order = (ready / "order").read_text().splitlines()
        assert order == ([sections[0]] if failing_section or headerless else list(sections))
        return signal, inspector

    with ThreadPoolExecutor(max_workers=2) as executor:
        for sig, inspector in executor.map(observe, ("first", "second")):
            assert sig.in_foreground and sig.win_id == 64 and sig.ui_node_count == 42
            assert sig.router_top == ("pages/Detail" if "frontend" in sections else "")
            assert sig.overlay_sheets == (2 if "overlay" in sections else 0)
            assert ("btn_go" in inspector) == ("inspector" in sections)
            if "navigation" in sections:
                assert sig.nav_destinations == ("| [Detail]{ Visible? Yes }",)
    assert observe("failed", sections[0]) == (None, "")
    # Actual WMS response at timeout: rc=0, with no ArkUI owner or payload.
    (tmp_path / sections[0]).write_text("WinId: 64\nParentWindowId: 0\n")
    assert observe("headerless", headerless=True) == (None, "")


@pytest.mark.parametrize("foreign", [
    _SAMPLE_INSPECTOR.replace(_BUNDLE, _BUNDLE + ".other"),
    _SAMPLE_INSPECTOR.replace("bundleName:" + _BUNDLE, "") + "\n  | bundleName:" + _BUNDLE,
])
def test_focused_window_requires_exact_header_owner_on_each_section(foreign):
    device = Mock()
    device.dump_windows.return_value = ShellResult(0, _WMS)
    probe = ShellArkUIProbe(device)
    device.shell.return_value = ShellResult(0, "64\n" + _SAMPLE_INSPECTOR)
    assert probe.probe_fused(_BUNDLE, include_runtime=False)[0].win_id == 64
    device.shell.return_value = ShellResult(0, "64\n" + "\n===ARKUI_SEP===\n".join([_SAMPLE_INSPECTOR] * 3 + [foreign]))
    assert probe.probe_fused(_BUNDLE) == (None, "")
    device.shell.return_value = ShellResult(0, "64\n" + foreign)
    assert probe.probe_fused(_BUNDLE, include_runtime=False) == (None, "")
    device.shell.return_value = ShellResult(0, "85\nWinId: 64\n" + _SAMPLE_INSPECTOR)
    assert probe.probe_fused(_BUNDLE, include_runtime=False) == (None, "")


def test_p1_only_full_dump_and_probe_overlap():
    rendezvous = Barrier(2, timeout=3)
    full = _sample_arkui_doc()
    inner, probe = Mock(), Mock()

    def dump():
        rendezvous.wait()
        return ShellResult(0, json.dumps(full))

    def sample(bundle, *, include_visual):
        rendezvous.wait()
        return ArkUIRuntimeSignal(win_id=64)

    inner.dump_layout.side_effect = dump
    probe.probe.side_effect = sample
    obs = configure_observation(inner, probe, _BUNDLE, lazy_observation=False)
    doc = json.loads(obs.dump_layout().output)
    assert doc.pop("__arkui_runtime__")["win_id"] == 64
    assert doc == full and obs.stats.full_uitest_dumps == 1


@pytest.mark.parametrize("tx", [False, True])
@pytest.mark.parametrize("nodes", [False, True])
def test_optional_caches_do_not_change_layout(tx, nodes):
    probe = Mock()
    probe.probe_fused.return_value = (
        ArkUIRuntimeSignal(win_id=64, ui_node_count=42, tx_flags="[100,1]"), _SAMPLE_INSPECTOR
    )
    reference = configure_observation(Mock(), probe, _BUNDLE).dump_layout()
    obs = configure_observation(Mock(), probe, _BUNDLE, enable_tx_cache=tx, enable_node_cache=nodes)
    assert obs.dump_layout() == obs.dump_layout() == reference
    assert obs.stats.hits_consecutive_tx == int(tx)
    assert bool(obs._refiner._node_cache) == nodes
    assert bool(obs._last_raw_json) == tx


@pytest.mark.parametrize("semantic", [False, True])
def test_tx_reuse_only_on_unchanged_poll(semantic):
    sig = ArkUIRuntimeSignal(win_id=64, ui_node_count=42, tx_flags="[100,1]")
    moved = _SAMPLE_INSPECTOR.replace("text: Go", "text: Done").replace("left: 100", "left: 50")
    inner, probe = Mock(), Mock()
    probe.probe_fused.side_effect = [(sig, raw) for raw in (
        _SAMPLE_INSPECTOR, _SAMPLE_INSPECTOR, moved, moved, moved, _SAMPLE_INSPECTOR,
    )]
    obs = configure_observation(inner, probe, _BUNDLE, semantic_equivalence=semantic)

    def button():
        scene = alpha_arkui(json.loads(obs.dump_layout().output), _BUNDLE)
        widget, = scene.interactive_widgets
        return widget.text, widget.center

    assert button() == button() == ("Go", (250, 360))
    obs.perform_input(InputAction(InputKind.CLICK, 250, 360))
    assert button() == ("Done", (200, 360))
    obs.perform_input(InputAction(InputKind.CLICK, 200, 360))
    assert button() == button() == ("Done", (200, 360))
    assert button() == ("Go", (250, 360))  # asynchronous change with no input
    assert (obs.stats.hits_inspector_synth, obs.stats.hits_consecutive_tx) == (4, 2)
    assert inner.perform_input.call_count == 2
    inner.dump_layout.assert_not_called()


@pytest.mark.parametrize("semantic", [False, True])
@pytest.mark.parametrize("inspector", ["", _SAMPLE_INSPECTOR.replace("|-> Button", "|-> XComponent")])
def test_first_opaque_sample_bypasses_until_next_launch(semantic, inspector):
    sig = ArkUIRuntimeSignal(win_id=64, ui_node_count=42, tx_flags="[100,1]")
    inner, probe = Mock(), Mock()
    probe.probe_fused.side_effect = [
        (sig, _SAMPLE_INSPECTOR), (sig, inspector),
        (ArkUIRuntimeSignal(win_id=85), _SAMPLE_INSPECTOR),
    ]
    inner.dump_layout.side_effect = [
        ShellResult(0, json.dumps(_canvas_doc(page))) for page in ("First", "Second", "Third")
    ]
    obs = configure_observation(inner, probe, _BUNDLE, semantic_equivalence=semantic)
    assert "btn_go" in obs.dump_layout().output
    for page in ("First", "Second", "Third"):
        doc = json.loads(obs.dump_layout().output)
        assert doc["children"][0]["attributes"]["pagePath"] == page
        obs.perform_input(InputAction(InputKind.BACK))
    assert probe.probe_fused.call_count == 2
    assert obs.stats.opaque_bypasses == 2 and obs.stats.hits_consecutive_tx == 0
    obs.force_stop(_BUNDLE)
    obs.start_ability(_BUNDLE, "EntryAbility")
    assert "btn_go" in obs.dump_layout().output
    assert obs.latest_signal.win_id == 85


@pytest.mark.parametrize("visible,height,clickable,enabled,scoped", [
    (1, 200, 1, 1, True),
    (0, 200, 1, 1, False),
    (1, 0, 1, 1, False),
    (1, 200, 0, 1, False),
    (1, 200, 1, 0, False),
])
def test_inspector_and_scene_only_scope_an_actionable_modal(visible, height, clickable, enabled, scoped):
    raw = _SAMPLE_INSPECTOR.replace("moduleName:entry", "moduleName:feature\nabilityName:Reader\npagePath:pages/Book")
    raw += f"""
    |-> BindSheet childSize:1
      | visible: {visible}
      | width: 550
      | height: {height}
      |-> Button childSize:0
        | text: Accept
        | clickable: {clickable}
        | enabled: {enabled}
        | width: 200
        | height: 80
"""
    sig = ArkUIRuntimeSignal(win_id=64, router_stack=(ArkUIRouterPage(1, "Home"), ArkUIRouterPage(2, "Book")),
                             overlay_sheets=1, nav_destinations=("Chapter",))
    refiner = IncrementalInspectorRefiner()
    for semantic in (True, False):
        doc, count = refiner.synthesize(raw, _BUNDLE, sig, semantic_refinement=semantic)
        assert count > 0
        window = doc["children"][0]
        attrs = window["attributes"]
        assert (attrs["bundleName"], attrs["moduleName"], attrs["abilityName"], attrs["pagePath"]) == (
            _BUNDLE, "feature", "Reader", "pages/Book",
        )
        assert ("btn_go" not in json.dumps(window)) == (scoped and semantic)
        scene = alpha_arkui(doc, _BUNDLE)
        assert (scene.modal_type == "BindSheet") == scoped
        assert ("btn_go" not in {w.widget_id for w in scene.widgets}) == scoped


def test_route_and_equivalence_need_actual_new_evidence():
    doc = _sample_arkui_doc(page="pages/Detail")
    expected = alpha_arkui(doc, _BUNDLE)
    page = ArkUIRouterPage(1, "Detail", "pages/")
    for sig in (ArkUIRuntimeSignal(win_id=44), ArkUIRuntimeSignal(router_stack=(page,))):
        actual = alpha_arkui({**doc, "__arkui_runtime__": sig.to_dict()}, _BUNDLE)
        assert (actual.route_key, actual.equivalence_id) == (expected.route_key, expected.equivalence_id)
    for sig in (ArkUIRuntimeSignal(router_stack=(ArkUIRouterPage(1, "Home"), page)),
                ArkUIRuntimeSignal(nav_destinations=("Chapter",)), ArkUIRuntimeSignal(overlay_masks=1)):
        actual = alpha_arkui(doc, _BUNDLE, sig)
        assert actual.route_key != expected.route_key and actual.equivalence_id != expected.equivalence_id


def test_p1_does_not_attach_runtime_from_a_displaced_window():
    probe, inner = Mock(), Mock()
    probe.probe.return_value = ArkUIRuntimeSignal(win_id=64, router_stack=(ArkUIRouterPage(1, "Private"),))
    foreign = _sample_arkui_doc(bundle="other.demo")
    switched = _sample_arkui_doc()
    switched["children"][0]["attributes"]["windowId"] = "85"
    obs = configure_observation(inner, probe, _BUNDLE, lazy_observation=False)
    for layout in (foreign, switched):
        inner.dump_layout.return_value = ShellResult(0, json.dumps(layout))
        assert json.loads(obs.dump_layout().output) == layout
        assert obs.latest_signal is None


def test_opaque_bypass_reopens_on_new_window_without_relaunch():
    probe, inner = Mock(), Mock()
    probe.probe_fused.side_effect = [
        (ArkUIRuntimeSignal(win_id=64), ""), (ArkUIRuntimeSignal(win_id=85), _SAMPLE_INSPECTOR),
    ]
    obs = configure_observation(inner, probe, _BUNDLE)
    for wid in (64, 85):
        layout = _canvas_doc()
        layout["children"][0]["attributes"]["hostWindowId"] = str(wid)
        inner.dump_layout.return_value = ShellResult(0, json.dumps(layout))
        assert json.loads(obs.dump_layout().output)["children"] == layout["children"]
    assert "btn_go" in obs.dump_layout().output
    assert probe.probe_fused.call_count == 2 and inner.dump_layout.call_count == 2


def test_unusable_top_sheet_does_not_promote_an_older_sheet():
    raw = _SAMPLE_INSPECTOR + """
    |-> BindSheet
      | width: 200
      | height: 200
      |-> Button
        | clickable: 1
        | width: 40
        | height: 40
    |-> BindSheet
      | visible: 1
      | width: 0
      | height: 0
"""
    doc, count = IncrementalInspectorRefiner().synthesize(raw, _BUNDLE)
    assert count == 2 and "btn_go" in json.dumps(doc)
    assert not alpha_arkui(doc, _BUNDLE).modal_type


def test_headerless_flutter_inspector_needs_owned_full_tree_for_breaker():
    device = Mock()
    device.dump_windows.return_value = ShellResult(0, _WMS)
    device.shell.return_value = ShellResult(0, "")
    flutter = _sample_arkui_doc()
    flutter["children"][0]["children"] = [{"attributes": {"type": "XComponent", "bounds": "[0,0][1080,2340]"}}]
    device.dump_layout.return_value = ShellResult(0, json.dumps(flutter))
    obs = configure_observation(device, ShellArkUIProbe(device), _BUNDLE, semantic_equivalence=False)
    assert obs.dump_layout() == obs.dump_layout() == device.dump_layout.return_value
    assert obs.stats.opaque_bypasses == 1 and device.dump_layout.call_count == 2
    device.shell.assert_called_once()


def test_empty_startup_inspector_reprobes_native_window():
    sig = ArkUIRuntimeSignal(win_id=64)
    inner, probe = Mock(), Mock()
    probe.probe_fused.side_effect = [(sig, ""), (sig, _SAMPLE_INSPECTOR)]
    inner.dump_layout.return_value = ShellResult(0, json.dumps(_sample_arkui_doc()))
    obs = configure_observation(inner, probe, _BUNDLE)
    obs.dump_layout()
    assert "btn_go" in obs.dump_layout().output
    assert obs.stats.opaque_bypasses == 0
    inner.dump_layout.assert_called_once()

def test_flutter_virtual_buttons_do_not_reenable_the_native_inspector():
    inner, probe = Mock(), Mock()
    sig = ArkUIRuntimeSignal(win_id=64)
    probe.probe_fused.side_effect = [(sig, ""), (sig, _SAMPLE_INSPECTOR)]
    doc = _canvas_doc()
    window = doc["children"][0]
    button = {"attributes": {"type": "Button", "clickable": "true", "bounds": "[2,2][8,8]"}}
    window["children"][0]["children"] = [button]
    obs = configure_observation(inner, probe, _BUNDLE)
    inner.dump_layout.side_effect = lambda: ShellResult(0, json.dumps(doc))
    obs.dump_layout()
    assert json.loads(obs.dump_layout().output)["children"] == [window]
    # A native button beside (not inside) the canvas reopens the fast path.
    window["children"].append(button)
    obs.dump_layout()
    obs.dump_layout()
    assert (probe.probe_fused.call_count, obs.stats.opaque_bypasses) == (2, 2)


@pytest.mark.parametrize("semantic", [False, True])
def test_embedded_accessibility_tree_uses_full_layout_then_resumes(semantic):
    raw = _SAMPLE_INSPECTOR + """
    |-> ModalPage childSize:1
      | width: 1080
      | height: 2340
      |-> UIExtensionComponent childSize:1
        | width: 1080
        | height: 2340
        | childTree: 1
        |-> UIExtensionSurface childSize:0
          | width: 1080
          | height: 2340
"""
    sig = ArkUIRuntimeSignal(win_id=30)
    inner, probe = Mock(), Mock()
    full = _sample_arkui_doc(item_texts=("Deny", "Allow"))
    inner.dump_layout.return_value = ShellResult(0, json.dumps(full))
    probe.probe_fused.side_effect = [(sig, raw), (sig, _SAMPLE_INSPECTOR)]
    obs = configure_observation(inner, probe, _BUNDLE, semantic_equivalence=semantic)
    assert "Deny" in obs.dump_layout().output
    obs.perform_input(InputAction(InputKind.CLICK, 443, 1246))
    assert "btn_go" in obs.dump_layout().output
    assert (obs.stats.full_uitest_dumps, obs.stats.hits_inspector_synth) == (1, 1)


def test_physical_page_and_visible_scroll_bounds_in_p2_only():
    sig = ArkUIRuntimeSignal(viewport=(0, 39, 1080, 2340), physical_ability="Reader", physical_page="pages/Settings")
    raw = (_SAMPLE_INSPECTOR.replace("|-> Column", "|-> Scroll").replace("height: 2000", "height: 250")
           .replace("left: 100\n", "left: 100.8\n").replace("width: 300\n", "width: 300.7\n"))
    doc, _ = IncrementalInspectorRefiner().synthesize(raw, _BUNDLE, sig, semantic_refinement=False)
    assert "__arkui_runtime__" not in doc
    window, = doc["children"]
    assert window["attributes"]["bounds"] == "[0,39][1080,2340]"
    assert window["attributes"]["pagePath"] == "pages/Settings"
    button = window["children"][0]["children"][0]["attributes"]
    assert (button["abilityName"], button["bounds"]) == ("Reader", "[100,300][401,350]")


def test_scaled_dialog_with_unscaled_descendant_needs_accessibility():
    # Oniro's closing dialog reports the scaled column width (306 px) but
    # pretends its button still extends to x=731 instead of x=679.
    raw = _SAMPLE_INSPECTOR + """
    |-> AlertDialog childSize:1
      | width: 1080
      | height: 2340
      |-> Column childSize:1
        | left: 387
        | top: 1090
        | width: 306
        | height: 160
        |-> Button childSize:0
          | left: 403
          | top: 1179
          | width: 328
          | height: 40
          | clickable: 1
"""
    for semantic in (False, True):
        assert IncrementalInspectorRefiner().synthesize(
            raw, _BUNDLE, semantic_refinement=semantic
        ) == (None, 0)
