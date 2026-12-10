"""Architectural room layout generator baseline package."""

from .brief import DesignBrief, RoomSpec, parse_brief, load_brief, polygon_area
from .bsp import (
    BSPLeaf,
    BSPNode,
    BspCandidate,
    aspect_ratio_penalty,
    generate_bsp_candidates,
    layout_aspect_penalty,
    materialize_bsp,
    place_doorways,
    rect_aspect_ratio,
    solve_bsp,
)
from .partitioner import LayoutResult, PlacedRoom, Rect, partition_strip_v0
from .scorer import (
    AuditReport,
    Doorway,
    ReachabilityAudit,
    RoomAudit,
    audit_layout,
    audit_reachability,
    shared_wall_segment,
)
from .svg_render import render_svg

__all__ = [
    "AuditReport",
    "BSPLeaf",
    "BSPNode",
    "BspCandidate",
    "DesignBrief",
    "Doorway",
    "LayoutResult",
    "PlacedRoom",
    "ReachabilityAudit",
    "Rect",
    "RoomAudit",
    "RoomSpec",
    "aspect_ratio_penalty",
    "audit_layout",
    "audit_reachability",
    "generate_bsp_candidates",
    "layout_aspect_penalty",
    "load_brief",
    "materialize_bsp",
    "parse_brief",
    "partition_strip_v0",
    "place_doorways",
    "polygon_area",
    "rect_aspect_ratio",
    "render_svg",
    "shared_wall_segment",
    "solve_bsp",
]
