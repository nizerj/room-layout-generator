"""Architectural SVG renderer for partitioned room layouts."""

from __future__ import annotations

from html import escape
from typing import Sequence

from .brief import DesignBrief
from .partitioner import LayoutResult
from .scorer import AuditReport, Doorway

TYPE_FILLS = {
    "living": "#1e3a5f",
    "kitchen": "#3f2e1e",
    "bedroom": "#29254a",
    "bathroom": "#164e4d",
    "hallway": "#27303f",
    "dining": "#3a2d44",
    "study": "#1f3b3b",
    "utility": "#33363b",
    "generic": "#283244",
}


def render_svg(
    brief: DesignBrief,
    layout: LayoutResult,
    audit: AuditReport | None = None,
    doorways: Sequence[Doorway] | None = None,
) -> str:
    """Render a DesignBrief and LayoutResult as a standalone architectural SVG."""
    min_x, min_y, max_x, max_y = brief.bounding_box
    pad = 1.1
    vw = (max_x - min_x) + pad * 2
    vh = (max_y - min_y) + pad * 2

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{min_x - pad:.3f} {min_y - pad:.3f} {vw:.3f} {vh:.3f}" '
        f'style="background:#0b1120;font-family:system-ui,-apple-system,sans-serif;">'
    ]

    # Room rectangles
    for placed in layout.placed_rooms:
        r = placed.rect
        fill = TYPE_FILLS.get(placed.spec.room_type, TYPE_FILLS["generic"])
        parts.append(
            f'<rect x="{r.x0:.4f}" y="{r.y0:.4f}" width="{r.width:.4f}" height="{r.height:.4f}" '
            f'fill="{fill}" fill-opacity="0.82" stroke="#94a3b8" stroke-width="0.06" />'
        )

    # Outer boundary polygon
    bpts = " ".join(f"{x:.4f},{y:.4f}" for x, y in brief.boundary)
    parts.append(
        f'<polygon points="{bpts}" fill="none" stroke="#f8fafc" stroke-width="0.14" stroke-linejoin="miter" />'
    )

    # Doorway connectors along shared walls
    if doorways:
        for door in doorways:
            parts.append(
                f'<line x1="{door.x0:.4f}" y1="{door.y0:.4f}" x2="{door.x1:.4f}" y2="{door.y1:.4f}" '
                f'stroke="#0b1120" stroke-width="0.12" stroke-linecap="butt" />'
            )
            parts.append(
                f'<line x1="{door.x0:.4f}" y1="{door.y0:.4f}" x2="{door.x1:.4f}" y2="{door.y1:.4f}" '
                f'stroke="#f59e0b" stroke-width="0.065" stroke-linecap="round" />'
            )

    # Adjacency link overlays
    placed_map = layout.by_id()
    if audit is not None:
        for adj in audit.adjacency_audits:
            c1 = placed_map[adj.room_a].rect.center
            c2 = placed_map[adj.room_b].rect.center
            color = "#22c55e" if adj.satisfied else "#ef4444"
            dash = "" if adj.satisfied else ' stroke-dasharray="0.16 0.12"'
            parts.append(
                f'<line x1="{c1[0]:.4f}" y1="{c1[1]:.4f}" x2="{c2[0]:.4f}" y2="{c2[1]:.4f}" '
                f'stroke="{color}" stroke-width="0.045"{dash} opacity="0.85" />'
            )

    # Labels and metrics
    audit_map = {r.id: r for r in audit.room_audits} if audit else {}
    for placed in layout.placed_rooms:
        cx, cy = placed.rect.center
        label = escape(placed.spec.label)
        realized = placed.realized_area
        target = placed.spec.target_area
        ext_tag = " [W]" if placed.spec.exterior_window else ""
        if placed.spec.id in audit_map:
            ra = audit_map[placed.spec.id]
            sub = f"{realized:.1f} / {target:.1f} m² ({ra.area_error_pct:.1f}%)"
            ext_color = "#38bdf8" if ra.exterior_window_ok else "#f87171"
        else:
            sub = f"{realized:.1f} / {target:.1f} m²"
            ext_color = "#cbd5e1"
        parts.append(
            f'<text x="{cx:.4f}" y="{cy - 0.14:.4f}" fill="#f8fafc" font-size="0.30" '
            f'font-weight="600" text-anchor="middle" dominant-baseline="central">{label}'
            f'<tspan fill="{ext_color}">{ext_tag}</tspan></text>'
        )
        parts.append(
            f'<text x="{cx:.4f}" y="{cy + 0.22:.4f}" fill="#cbd5e1" font-size="0.22" '
            f'text-anchor="middle" dominant-baseline="central">{sub}</text>'
        )

    parts.append("</svg>")
    return "\n".join(parts)
