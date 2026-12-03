"""Single-pass ArkUI scene builder, overlay scoping, and equivalence class hashing."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any

from testing_core import LayoutTree

from .runtime import ArkUIRuntimeSignal

_BOUNDS_RE = re.compile(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")
_DIGITS_RE = re.compile(r"\d+")
_WS_RE = re.compile(r"\s+")

ARKUI_MODAL_TYPES = frozenset({
    "Dialog",
    "AlertDialog",
    "CustomDialog",
    "SheetPage",
    "BindSheet",
    "Popup",
    "Menu",
    "ModalPage",
    "OverlayManager",
    "ActionSheet",
})

ARKUI_REPEAT_ITEM_TYPES = frozenset({
    "ListItem",
    "ListItemGroup",
    "GridItem",
    "FlowItem",
})

ARKUI_SCROLL_AXES: dict[str, str] = {
    "List": "vertical",
    "Scroll": "vertical",
    "Grid": "vertical",
    "WaterFlow": "vertical",
    "Refresh": "vertical",
    "Swiper": "horizontal",
    "Tabs": "horizontal",
    "TabContent": "horizontal",
    "android.widget.ScrollView": "vertical",
    "android.widget.ListView": "vertical",
    "android.widget.HorizontalScrollView": "horizontal",
}

ARKUI_EDITABLE_TYPES = frozenset({"TextInput", "TextArea", "Search", "RichEditor"})

ARKUI_CANVAS_TYPES = frozenset({
    "XComponent",
    "Surface",
    "FlutterView",
    "Canvas",
})
ARKUI_OPAQUE_SURFACE_TYPES = ARKUI_CANVAS_TYPES | {"Web"}


def normalize_text(text: str) -> str:
    """Mask dynamic digits/timestamps/counters and collapse whitespace."""
    if not text:
        return ""
    s = _DIGITS_RE.sub("#", text.strip())
    s = _WS_RE.sub(" ", s)
    return s[:24]


def _parse_bounds(raw: Any) -> tuple[int, int, int, int] | None:
    if isinstance(raw, tuple) and len(raw) == 4:
        return raw
    m = _BOUNDS_RE.search(str(raw or ""))
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)))


def _infer_scroll_axis(wtype: str, attrs: dict[str, Any], scrollable: bool) -> str:
    for k in ("listDirection", "scrollDirection", "scrollAxis", "axis", "orientation"):
        v = str(attrs.get(k) or "").strip().lower()
        if "horiz" in v or v == "row":
            return "horizontal"
        if "vert" in v or v == "column":
            return "vertical"
    if wtype == "Swiper":
        vert = str(attrs.get("vertical") or "").strip().lower()
        if vert == "true":
            return "vertical"
        return "horizontal"
    if wtype in ARKUI_SCROLL_AXES:
        return ARKUI_SCROLL_AXES[wtype]
    if scrollable:
        return "vertical"
    return ""


@dataclass(frozen=True)
class ArkUIWidget:
    """Normalized ArkUI widget with bounds-free structural identity."""

    widget_type: str
    widget_id: str  # ArkUI `id` or `key`
    text: str
    norm_text: str
    description: str
    bounds: tuple[int, int, int, int] | None
    depth: int
    clickable: bool
    long_clickable: bool
    scrollable: bool
    scroll_axis: str
    checkable: bool
    checked: bool
    selected: bool
    enabled: bool
    editable: bool
    focused: bool
    bundle_name: str
    page_path: str
    ability_name: str
    inside_repeat: bool = False

    @property
    def center(self) -> tuple[int, int] | None:
        if not self.bounds:
            return None
        return ((self.bounds[0] + self.bounds[2]) // 2, (self.bounds[1] + self.bounds[3]) // 2)

    @property
    def is_interactive(self) -> bool:
        return self.clickable or self.long_clickable or self.scrollable or self.editable or self.checkable

    @property
    def stable_key(self) -> str:
        """Bounds-free stable widget identity for deduplication, Q-tables, and replay."""
        eff_txt = "" if self.inside_repeat else self.norm_text
        flags = (
            f"{int(self.clickable)}{int(self.long_clickable)}{int(self.scrollable)}"
            f"{int(self.checked)}{int(self.selected)}{int(self.enabled)}"
        )
        return f"{self.widget_type}|{self.widget_id}|{flags}|{eff_txt}"


@dataclass(frozen=True)
class RouteDomain:
    """R coordinate of product abstract domain \\hat{\\Sigma} = R x O x S."""

    bundle: str
    ability: str
    router_stack: tuple[str, ...]
    nav_destinations: tuple[str, ...]
    known: bool = True

    def canonical_tuple(self) -> tuple[Any, ...]:
        return (self.bundle, self.ability, self.router_stack, self.nav_destinations, self.known)


@dataclass(frozen=True)
class OverlayDomain:
    """O coordinate of product abstract domain \\hat{\\Sigma} = R x O x S."""

    modal_type: str
    sheets: int | None
    modals: int | None
    masks: int | None
    known: bool = True

    def canonical_tuple(self) -> tuple[Any, ...]:
        return (self.modal_type, self.sheets, self.modals, self.masks, self.known)


@dataclass(frozen=True)
class StructuralDomain:
    """S coordinate of product abstract domain \\hat{\\Sigma} = R x O x S with \\nabla_repeat."""

    tokens: frozenset[str]
    repeat_templates: frozenset[str]

    def canonical_tuple(self) -> tuple[Any, ...]:
        return (tuple(sorted(self.tokens)), tuple(sorted(self.repeat_templates)))


@dataclass(frozen=True)
class AbstractState:
    """Element of product abstract domain \\hat{\\Sigma} = R x O x S (Algorithm 2: \\alpha_ArkUI)."""

    route: RouteDomain
    overlay: OverlayDomain
    structure: StructuralDomain
    complete: bool

    def canonical_key(self) -> tuple[Any, ...]:
        return (
            self.route.canonical_tuple(),
            self.overlay.canonical_tuple(),
            self.structure.canonical_tuple(),
            self.complete,
        )


def _widen_repeat(child_templates: list[str]) -> frozenset[str]:
    """Local repeat widening \\nabla_repeat: collapse row multiplicity {1, 2, ...} -> Present per distinct template.

    Never truncates distinct templates (preserves distinct action kinds, stable keys, or checked states).
    """
    return frozenset(f"REPEAT:{tpl}" for tpl in child_templates if tpl)


@dataclass(frozen=True)
class ArkUIScene:
    """Unified ArkUI GUI model consumed by all 6 testing tools (Algorithm 2 output)."""

    bundle_name: str
    ability_name: str
    page_path: str
    modal_type: str
    route_key: str
    structural_hash: str
    equivalence_id: str
    widgets: tuple[ArkUIWidget, ...]
    interactive_widgets: tuple[ArkUIWidget, ...]
    is_opaque_surface: bool
    runtime: ArkUIRuntimeSignal | None
    scoped_dict: dict[str, Any]
    abstract_state: AbstractState | None = None
    abstract_key: tuple[Any, ...] = ()
    complete: bool = True


def _has_area(attrs: dict[str, Any]) -> bool:
    bounds = _parse_bounds(attrs.get("bounds"))
    return bool(bounds and bounds[2] > bounds[0] and bounds[3] > bounds[1])


def actionable_modal(root: dict[str, Any], target_bundle: str | None = None) -> dict[str, Any] | None:
    """Return the top visible modal only if it has area and usable descendants."""
    top = None
    top_enabled = False

    def find(node: dict[str, Any], owner: str, enabled: bool) -> None:
        nonlocal top, top_enabled
        attrs = node.get("attributes") or {}
        if str(attrs.get("visible", "true")).lower() == "false":
            return
        owner = attrs.get("bundleName") or owner
        enabled = enabled and str(attrs.get("enabled", "true")).lower() != "false"
        if (target_bundle is None or owner == target_bundle) and (
            attrs.get("type") in ARKUI_MODAL_TYPES or str(attrs.get("modal")).lower() == "true"
        ):
            top, top_enabled = node, enabled
        for child in node.get("children") or ():
            if isinstance(child, dict):
                find(child, owner, enabled)

    def actionable(node: dict[str, Any], inherited_owner: str | None) -> bool:
        attrs = node.get("attributes") or {}
        if any(str(attrs.get(flag)).lower() == "false" for flag in ("visible", "enabled")):
            return False
        owner = attrs.get("bundleName") or inherited_owner
        kind = attrs.get("type")
        if (target_bundle is None or owner == target_bundle) and kind not in ARKUI_CANVAS_TYPES and _has_area(attrs):
            if (kind in ARKUI_SCROLL_AXES or (kind in ARKUI_EDITABLE_TYPES and "editable" not in attrs)
                    or any(str(attrs.get(flag)).lower() == "true"
                           for flag in ("clickable", "longClickable", "scrollable", "editable", "checkable"))):
                return True
        return any(actionable(child, owner) for child in node.get("children") or () if isinstance(child, dict))

    find(root, "", True)
    if top is not None and top_enabled and _has_area(top["attributes"]):
        if any(actionable(child, target_bundle) for child in top.get("children") or () if isinstance(child, dict)):
            return top
    return None


def _select_active_scope(root_dict: dict[str, Any], target_bundle: str) -> tuple[dict[str, Any], str]:
    """Choose an owned window and retain its physical identity when scoping."""
    windows: list[tuple[bool, dict[str, Any]]] = []

    def find_windows(node: dict[str, Any], owner: str, depth: int) -> None:
        attrs = node.get("attributes") or {}
        if str(attrs.get("visible", "true")).lower() == "false":
            return
        owner = attrs.get("bundleName") or owner
        if owner == target_bundle and attrs.get("type") in ("WindowScene", "Window", "root"):
            windows.append((str(attrs.get("focused")).lower() == "true", node))
        if depth < 2:
            for child in node.get("children") or ():
                if isinstance(child, dict):
                    find_windows(child, owner, depth + 1)

    find_windows(root_dict, "", 0)
    window = max(reversed(windows), key=lambda item: item[0])[1] if windows else root_dict
    # A sheet can be either inside its window or a separate top-level surface.
    surface = window
    siblings = root_dict.get("children") or []
    for i, sibling in enumerate(siblings):
        if sibling is window:
            sheets = [node for node in siblings[i + 1:] if isinstance(node, dict)
                      and (node.get("attributes") or {}).get("type") in ARKUI_MODAL_TYPES]
            if sheets:
                surface = {"children": [window, *sheets]}
            break
    modal = actionable_modal(surface, target_bundle)
    if modal is None:
        return window, ""
    attrs = dict(modal.get("attributes") or {})
    parent_attrs = window.get("attributes") or {}
    for key in ("bundleName", "abilityName", "moduleName", "pagePath"):
        if not attrs.get(key) and parent_attrs.get(key):
            attrs[key] = parent_attrs[key]
    attrs.setdefault("bundleName", target_bundle)  # owner verified during traversal
    return {**modal, "attributes": attrs}, str(attrs.get("type") or "")


def _enrich_scoped_dict(node: dict[str, Any], target_bundle: str) -> dict[str, Any]:
    """Return a clean, ArkUI-normalized shallow-cloned dict tree without forging ownership."""
    if not isinstance(node, dict):
        return {}
    attrs = dict(node.get("attributes") or {})
    wtype = str(attrs.get("type") or "")
    # Bridge ArkUI `key` into `id` when `id` is empty
    if not attrs.get("id") and attrs.get("key"):
        attrs["id"] = attrs["key"]
    scrollable = str(attrs.get("scrollable", "false")).lower() == "true" or (wtype in ARKUI_SCROLL_AXES)
    if scrollable and not attrs.get("scrollDirection"):
        axis = _infer_scroll_axis(wtype, attrs, scrollable)
        if axis:
            attrs["scrollDirection"] = axis
    children = [
        _enrich_scoped_dict(ch, target_bundle)
        for ch in (node.get("children") or [])
        if isinstance(ch, dict)
    ]
    return {"attributes": attrs, "children": children}


def canonical_route_key(ability: str, page: str, modal: str, runtime: ArkUIRuntimeSignal | None) -> str:
    """Add runtime distinctions only when they carry actual route evidence."""
    stack = runtime.router_paths if runtime else ()
    route = f"{ability}|page={'>'.join(stack) or page or 'unknown'}"
    if runtime and runtime.normalized_nav:
        route += "|nav=" + "|".join(runtime.normalized_nav)
    if runtime and (runtime.overlay_sheets or runtime.overlay_modals or runtime.overlay_masks):
        route += f"|ov={runtime.overlay_key}"
    return f"{route}|modal={modal}"


def build_scene_from_dict(
    root_dict: dict[str, Any],
    target_bundle: str,
    runtime: ArkUIRuntimeSignal | None = None,
) -> ArkUIScene:
    """Build a unified `ArkUIScene` from a raw uitest dict + optional runtime signal."""
    # Extract embedded runtime signal if injected by ArkUIObservingDevice
    if runtime is None and isinstance(root_dict, dict):
        rt_raw = root_dict.get("__arkui_runtime__")
        if isinstance(rt_raw, dict):
            runtime = ArkUIRuntimeSignal.from_dict(rt_raw)

    scope_node, modal_type = _select_active_scope(root_dict, target_bundle)
    widgets: list[ArkUIWidget] = []
    pages: list[str] = []
    abilities: list[str] = []
    tokens: set[str] = set()
    all_repeat_templates: set[str] = set()
    semantic_count = 0
    has_opaque_surface = False

    def summarize(node: dict[str, Any], eff_b: str, eff_p: str, eff_a: str, depth: int, inside_repeat: bool) -> str:
        nonlocal semantic_count, has_opaque_surface
        if not isinstance(node, dict):
            return ""
        attrs = node.get("attributes") or {}
        b = str(attrs.get("bundleName") or "") or eff_b
        p = str(attrs.get("pagePath") or "") or eff_p
        a = str(attrs.get("abilityName") or "") or eff_a
        if str(attrs.get("visible", "true")).lower() == "false":
            return ""

        wtype = str(attrs.get("type") or "")
        if b == target_bundle:
            if p and p not in pages:
                pages.append(p)
            if a and a not in abilities:
                abilities.append(a)
            if wtype in ARKUI_OPAQUE_SURFACE_TYPES:
                has_opaque_surface = True

        wid = str(attrs.get("id") or attrs.get("key") or "")
        raw_text = str(attrs.get("text") or "")
        desc = str(attrs.get("description") or attrs.get("accessibilityText") or "")
        ntxt = normalize_text(raw_text or desc)
        bounds = _parse_bounds(attrs.get("bounds"))
        clickable = str(attrs.get("clickable", "false")).lower() == "true"
        long_clickable = str(attrs.get("longClickable", "false")).lower() == "true"
        scrollable = str(attrs.get("scrollable", "false")).lower() == "true" or (wtype in ARKUI_SCROLL_AXES)
        scroll_axis = _infer_scroll_axis(wtype, attrs, scrollable)
        checkable = str(attrs.get("checkable", "false")).lower() == "true"
        checked = str(attrs.get("checked", "false")).lower() == "true"
        selected = str(attrs.get("selected", "false")).lower() == "true"
        enabled = str(attrs.get("enabled", "true")).lower() != "false"
        editable = str(attrs.get("editable", wtype in ARKUI_EDITABLE_TYPES)).lower() == "true"
        focused = str(attrs.get("focused", "false")).lower() == "true"

        w = ArkUIWidget(
            widget_type=wtype,
            widget_id=wid,
            text=raw_text[:80],
            norm_text=ntxt,
            description=desc[:80],
            bounds=bounds,
            depth=depth,
            clickable=clickable,
            long_clickable=long_clickable,
            scrollable=scrollable,
            scroll_axis=scroll_axis,
            checkable=checkable,
            checked=checked,
            selected=selected,
            enabled=enabled,
            editable=editable,
            focused=focused,
            bundle_name=b,
            page_path=p,
            ability_name=a,
            inside_repeat=inside_repeat,
        )
        if b == target_bundle:
            widgets.append(w)

        is_repeat = wtype in ARKUI_REPEAT_ITEM_TYPES
        child_sigs: list[str] = []
        repeat_child_tpls: list[str] = []
        for ch in node.get("children") or []:
            cs = summarize(ch, b, p, a, depth + 1, inside_repeat or is_repeat)
            if not cs:
                continue
            ch_type = str(((ch.get("attributes") or {}).get("type") or "")) if isinstance(ch, dict) else ""
            if ch_type in ARKUI_REPEAT_ITEM_TYPES:
                repeat_child_tpls.append(cs)
            else:
                child_sigs.append(cs)

        # Apply \nabla_repeat at the parent container AFTER complete child summaries
        if repeat_child_tpls:
            all_repeat_templates.update(_widen_repeat(repeat_child_tpls))

        is_semantic = b == target_bundle and (
            clickable
            or scrollable
            or checkable
            or editable
            or wid
            or (ntxt and not inside_repeat)
            or wtype in ("Tabs", "TabBar", "Navigation", "NavDestination")
        )
        if is_semantic:
            semantic_count += 1
            tok = w.stable_key
            if not inside_repeat and not is_repeat:
                tokens.add(tok)
            if is_repeat:
                # Include BOTH self flags AND nested child semantic states (e.g. Toggle inside clickable ListItem)
                nested = ",".join(sorted(set(child_sigs)))
                return f"{tok}({nested})" if nested else tok
            return tok

        if is_repeat:
            nested = ",".join(sorted(set(child_sigs)))
            return f"{wtype}({nested})"
        if child_sigs and inside_repeat:
            return ",".join(sorted(set(child_sigs)))
        return ""

    summarize(scope_node, target_bundle if modal_type else "", "", "", 0, False)

    ability_name = abilities[-1] if abilities else ""
    page_path = (runtime.router_top if runtime and runtime.router_top else "") or (pages[-1] if pages else "")
    is_opaque = has_opaque_surface and semantic_count <= 3

    router_stack = runtime.router_paths if (runtime and runtime.router_paths) else ((page_path,) if page_path else ())
    nav_dests = runtime.normalized_nav if runtime is not None else ()
    route_domain = RouteDomain(
        bundle=target_bundle,
        ability=ability_name or "EntryAbility",
        router_stack=router_stack,
        nav_destinations=nav_dests,
        known=bool(router_stack or nav_dests or ability_name),
    )
    overlay_domain = OverlayDomain(
        modal_type=modal_type,
        sheets=runtime.overlay_sheets if runtime is not None else None,
        modals=runtime.overlay_modals if runtime is not None else None,
        masks=runtime.overlay_masks if runtime is not None else None,
        known=(runtime is not None) or bool(modal_type),
    )
    struct_domain = StructuralDomain(
        tokens=frozenset(tokens),
        repeat_templates=frozenset(all_repeat_templates),
    )
    complete = bool(widgets) and route_domain.known
    abstract_state = AbstractState(
        route=route_domain,
        overlay=overlay_domain,
        structure=struct_domain,
        complete=complete,
    )
    abstract_key = abstract_state.canonical_key()

    route_key = canonical_route_key(route_domain.ability, page_path, modal_type, runtime)

    struct_raw = f"page={page_path}|modal={modal_type}|" + "\n".join(
        sorted(tokens | all_repeat_templates)
    )
    structural_hash = hashlib.sha1(struct_raw.encode("utf-8")).hexdigest()[:16]

    if is_opaque and runtime is not None and runtime.frame_dhash:
        eq_raw = f"{route_key}||VIS:{runtime.frame_dhash}"
    else:
        eq_raw = f"{route_key}||{structural_hash}"
    equivalence_id = hashlib.sha1(eq_raw.encode("utf-8")).hexdigest()[:16]

    interactive = tuple(w for w in widgets if w.is_interactive and w.bounds is not None)
    scoped_dict = _enrich_scoped_dict(scope_node, target_bundle)

    return ArkUIScene(
        bundle_name=target_bundle,
        ability_name=route_domain.ability,
        page_path=page_path,
        modal_type=modal_type,
        route_key=route_key,
        structural_hash=structural_hash,
        equivalence_id=equivalence_id,
        widgets=tuple(widgets),
        interactive_widgets=interactive,
        is_opaque_surface=is_opaque,
        runtime=runtime,
        scoped_dict=scoped_dict,
        abstract_state=abstract_state,
        abstract_key=abstract_key,
        complete=complete,
    )


alpha_arkui = build_scene_from_dict


def build_scene(
    tree: LayoutTree,
    target_bundle: str,
    runtime: ArkUIRuntimeSignal | None = None,
) -> ArkUIScene:
    """Build a unified `ArkUIScene` directly from `testing_core.LayoutTree`."""
    roots = [n.node for n in tree.nodes if n.parent_index is None]
    if not roots:
        empty: dict[str, Any] = {"attributes": {"bundleName": target_bundle}, "children": []}
        return build_scene_from_dict(empty, target_bundle, runtime=runtime)
    if len(roots) == 1:
        root_dict = roots[0]
    else:
        root_dict = {"attributes": {"type": "root"}, "children": roots}
    return build_scene_from_dict(root_dict, target_bundle, runtime=runtime)
