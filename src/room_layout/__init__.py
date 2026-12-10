"""Architectural room layout generator baseline package."""

from .brief import DesignBrief, RoomSpec, parse_brief, load_brief, polygon_area
from .partitioner import LayoutResult, PlacedRoom, Rect, partition_strip_v0
from .scorer import AuditReport, RoomAudit, audit_layout
from .svg_render import render_svg

__all__ = [
    "AuditReport",
    "DesignBrief",
    "LayoutResult",
    "PlacedRoom",
    "Rect",
    "RoomAudit",
    "RoomSpec",
    "audit_layout",
    "load_brief",
    "parse_brief",
    "partition_strip_v0",
    "polygon_area",
    "render_svg",
]
