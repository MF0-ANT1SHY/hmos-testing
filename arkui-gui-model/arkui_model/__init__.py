"""Modular ArkUI GUI modeling, equivalence classes, and two-tier lazy observation."""

from .inspector import IncrementalInspectorRefiner, parse_inspector_nodes
from .lazy import ArkUIObservingDevice, LazyCacheStats
from .runtime import (
    ArkUILightweightProbe,
    ArkUIRouterPage,
    ArkUIRuntimeSignal,
    ShellArkUIProbe,
    compute_dhash_from_bytes,
    hamming64,
    hash_inspector_local_features,
    parse_frontend,
    parse_navigation,
    parse_overlay,
    parse_windows_for_bundle,
)
from .scene import (
    ARKUI_MODAL_TYPES,
    ARKUI_REPEAT_ITEM_TYPES,
    ARKUI_SCROLL_AXES,
    ArkUIScene,
    ArkUIWidget,
    build_scene,
    build_scene_from_dict,
    normalize_text,
)

__all__ = [
    "ARKUI_MODAL_TYPES",
    "ARKUI_REPEAT_ITEM_TYPES",
    "ARKUI_SCROLL_AXES",
    "ArkUILightweightProbe",
    "ArkUIObservingDevice",
    "ArkUIRouterPage",
    "ArkUIRuntimeSignal",
    "ArkUIScene",
    "ArkUIWidget",
    "IncrementalInspectorRefiner",
    "LazyCacheStats",
    "ShellArkUIProbe",
    "build_scene",
    "build_scene_from_dict",
    "compute_dhash_from_bytes",
    "hamming64",
    "normalize_text",
    "parse_frontend",
    "parse_navigation",
    "parse_overlay",
    "parse_windows_for_bundle",
]
