"""Architectural CAD SVG renderer for partitioned room layouts."""

from __future__ import annotations

from html import escape
from typing import Sequence

from .brief import DesignBrief
from .partitioner import LayoutResult, PlacedRoom, Rect
from .scorer import AuditReport, Doorway

EPS = 1e-4

TYPE_FILLS = {
    "living": "#162d4c",
    "kitchen": "#362519",
    "bedroom": "#231f42",
    "bathroom": "#123b3c",
    "hallway": "#1e2736",
    "dining": "#30233b",
    "study": "#183333",
    "utility": "#262a33",
    "generic": "#1d2738",
}

TRANSIT_TYPES = {"hallway", "corridor", "entry", "foyer", "vestibule", "living"}

FONT_SANS = "ui-sans-serif, system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif"
FONT_MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"


def _bay_segments_along_edge(
    placed_rooms: Sequence[PlacedRoom],
    edge: str,
    bbox: tuple[float, float, float, float],
) -> list[tuple[float, float]]:
    """Return sorted contiguous bay intervals along one side of the bounding box."""
    min_x, min_y, max_x, max_y = bbox
    spans: list[tuple[float, float]] = []
    for placed in placed_rooms:
        r = placed.rect
        if edge == "top" and abs(r.y0 - min_y) <= EPS and r.width > EPS:
            spans.append((r.x0, r.x1))
        elif edge == "bottom" and abs(r.y1 - max_y) <= EPS and r.width > EPS:
            spans.append((r.x0, r.x1))
        elif edge == "left" and abs(r.x0 - min_x) <= EPS and r.height > EPS:
            spans.append((r.y0, r.y1))
        elif edge == "right" and abs(r.x1 - max_x) <= EPS and r.height > EPS:
            spans.append((r.y0, r.y1))
    spans.sort(key=lambda item: (item[0], item[1]))
    return spans


def _render_dimension_chain(
    parts: list[str],
    spans: Sequence[tuple[float, float]],
    axis: str,
    line_coord: float,
    anchor_coord: float,
    text_offset: float,
) -> None:
    """Render an architectural dimension chain with extension lines, 45-degree ticks, and labels."""
    if not spans:
        return

    tick = 0.09
    ext_gap = 0.08 if line_coord > anchor_coord else -0.08
    ext_over = 0.12 if line_coord > anchor_coord else -0.12

    # Collect unique boundary ticks along the chain
    ticks: list[float] = [spans[0][0]]
    for start, end in spans:
        if abs(start - ticks[-1]) > EPS:
            ticks.append(start)
        if abs(end - ticks[-1]) > EPS:
            ticks.append(end)

    if axis == "horizontal":
        x_start, x_end = ticks[0], ticks[-1]
        parts.append(
            f'<line x1="{x_start:.4f}" y1="{line_coord:.4f}" x2="{x_end:.4f}" y2="{line_coord:.4f}" '
            f'stroke="#64748b" stroke-width="0.028" />'
        )
        for tx in ticks:
            parts.append(
                f'<line x1="{tx:.4f}" y1="{anchor_coord + ext_gap:.4f}" '
                f'x2="{tx:.4f}" y2="{line_coord + ext_over:.4f}" '
                f'stroke="#475569" stroke-width="0.022" />'
            )
            parts.append(
                f'<line x1="{tx - tick:.4f}" y1="{line_coord + tick:.4f}" '
                f'x2="{tx + tick:.4f}" y2="{line_coord - tick:.4f}" '
                f'stroke="#cbd5e1" stroke-width="0.042" />'
            )
        for s0, s1 in spans:
            length = s1 - s0
            if length < 0.45:
                continue
            mid = 0.5 * (s0 + s1)
            font_sz = 0.23 if length >= 1.1 else 0.18
            parts.append(
                f'<text x="{mid:.4f}" y="{line_coord + text_offset:.4f}" fill="#cbd5e1" '
                f'font-family="{FONT_MONO}" font-size="{font_sz:.3f}" font-weight="500" '
                f'text-anchor="middle" dominant-baseline="central">{length:.2f} m</text>'
            )
    else:
        y_start, y_end = ticks[0], ticks[-1]
        parts.append(
            f'<line x1="{line_coord:.4f}" y1="{y_start:.4f}" x2="{line_coord:.4f}" y2="{y_end:.4f}" '
            f'stroke="#64748b" stroke-width="0.028" />'
        )
        for ty in ticks:
            parts.append(
                f'<line x1="{anchor_coord + ext_gap:.4f}" y1="{ty:.4f}" '
                f'x2="{line_coord + ext_over:.4f}" y2="{ty:.4f}" '
                f'stroke="#475569" stroke-width="0.022" />'
            )
            parts.append(
                f'<line x1="{line_coord - tick:.4f}" y1="{ty + tick:.4f}" '
                f'x2="{line_coord + tick:.4f}" y2="{ty - tick:.4f}" '
                f'stroke="#cbd5e1" stroke-width="0.042" />'
            )
        for s0, s1 in spans:
            length = s1 - s0
            if length < 0.45:
                continue
            mid = 0.5 * (s0 + s1)
            tx = line_coord + text_offset
            font_sz = 0.23 if length >= 1.1 else 0.18
            parts.append(
                f'<text x="{tx:.4f}" y="{mid:.4f}" fill="#cbd5e1" '
                f'font-family="{FONT_MONO}" font-size="{font_sz:.3f}" font-weight="500" '
                f'text-anchor="middle" dominant-baseline="central" '
                f'transform="rotate(-90 {tx:.4f} {mid:.4f})">{length:.2f} m</text>'
            )


def _choose_door_swing_normal(
    door: Doorway,
    placed_map: dict[str, PlacedRoom],
) -> tuple[float, float]:
    """Choose the unit normal vector pointing into the room that receives the door swing."""
    ra = placed_map.get(door.room_a)
    rb = placed_map.get(door.room_b)
    if ra is None or rb is None:
        return (1.0, 0.0) if door.orientation == "vertical" else (0.0, 1.0)

    def _swing_preference(target: PlacedRoom) -> tuple[int, int, float]:
        depth = target.rect.width if door.orientation == "vertical" else target.rect.height
        has_clearance = 1 if depth >= door.width + 0.08 else 0
        is_non_transit = 1 if target.spec.room_type.lower() not in TRANSIT_TYPES else 0
        return (has_clearance, is_non_transit, target.rect.area)

    chosen = ra if _swing_preference(ra) >= _swing_preference(rb) else rb
    cx, cy = chosen.rect.center
    mx, my = door.center
    if door.orientation == "vertical":
        return (1.0, 0.0) if cx >= mx else (-1.0, 0.0)
    return (0.0, 1.0) if cy >= my else (0.0, -1.0)


def _render_doorway(parts: list[str], door: Doorway, placed_map: dict[str, PlacedRoom]) -> None:
    """Render wall opening, jamb ticks, door leaf, and 90-degree architectural swing arc."""
    if door.orientation == "vertical":
        hx, hy = door.x0, min(door.y0, door.y1)
        lx, ly = door.x1, max(door.y0, door.y1)
    else:
        hx, hy = min(door.x0, door.x1), door.y0
        lx, ly = max(door.x0, door.x1), door.y1

    dx = lx - hx
    dy = ly - hy
    w = (dx * dx + dy * dy) ** 0.5
    if w <= EPS:
        return

    ux, uy = dx / w, dy / w
    nx, ny = _choose_door_swing_normal(door, placed_map)

    tx = hx + nx * w
    ty = hy + ny * w
    sweep = 1 if (ux * ny - uy * nx) > 0 else 0

    color = "#f59e0b" if door.required_adjacency else "#2dd4bf"

    # Clear the wall segment across the doorway span
    parts.append(
        f'<line x1="{hx:.4f}" y1="{hy:.4f}" x2="{lx:.4f}" y2="{ly:.4f}" '
        f'stroke="#070d19" stroke-width="0.24" stroke-linecap="butt" />'
    )

    # Door jamb end ticks perpendicular to the wall
    jamb = 0.085
    for px, py in ((hx, hy), (lx, ly)):
        parts.append(
            f'<line x1="{px - nx * jamb:.4f}" y1="{py - ny * jamb:.4f}" '
            f'x2="{px + nx * jamb:.4f}" y2="{py + ny * jamb:.4f}" '
            f'stroke="#cbd5e1" stroke-width="0.045" stroke-linecap="square" />'
        )

    # Subtle threshold line
    parts.append(
        f'<line x1="{hx:.4f}" y1="{hy:.4f}" x2="{lx:.4f}" y2="{ly:.4f}" '
        f'stroke="{color}" stroke-width="0.022" stroke-dasharray="0.06 0.06" opacity="0.45" />'
    )

    # Quarter-circle swing arc from latch L to open tip T
    parts.append(
        f'<path d="M {lx:.4f} {ly:.4f} A {w:.4f} {w:.4f} 0 0 {sweep} {tx:.4f} {ty:.4f}" '
        f'fill="{color}" fill-opacity="0.08" stroke="{color}" stroke-width="0.036" '
        f'stroke-dasharray="0.09 0.07" opacity="0.92" />'
    )

    # Door leaf
    parts.append(
        f'<line x1="{hx:.4f}" y1="{hy:.4f}" x2="{tx:.4f}" y2="{ty:.4f}" '
        f'stroke="{color}" stroke-width="0.075" stroke-linecap="round" />'
    )
    parts.append(f'<circle cx="{hx:.4f}" cy="{hy:.4f}" r="0.045" fill="{color}" />')


def _render_exterior_windows(
    parts: list[str],
    rect: Rect,
    bbox: tuple[float, float, float, float],
    ok: bool,
) -> None:
    """Render architectural glazing bars along exterior edges of window-requiring rooms."""
    min_x, min_y, max_x, max_y = bbox
    candidates: list[tuple[float, tuple[float, float, float, float]]] = []

    if abs(rect.y0 - min_y) <= EPS and rect.width >= 0.65:
        candidates.append((rect.width, (rect.x0, min_y, rect.x1, min_y)))
    if abs(rect.y1 - max_y) <= EPS and rect.width >= 0.65:
        candidates.append((rect.width, (rect.x0, max_y, rect.x1, max_y)))
    if abs(rect.x0 - min_x) <= EPS and rect.height >= 0.65:
        candidates.append((rect.height, (min_x, rect.y0, min_x, rect.y1)))
    if abs(rect.x1 - max_x) <= EPS and rect.height >= 0.65:
        candidates.append((rect.height, (max_x, rect.y0, max_x, rect.y1)))

    if not candidates:
        return

    candidates.sort(key=lambda item: -item[0])
    chosen_edges = [candidates[0]]
    if len(candidates) > 1 and candidates[1][0] >= 1.5:
        chosen_edges.append(candidates[1])

    glaze_color = "#38bdf8" if ok else "#f87171"
    for edge_len, (ex0, ey0, ex1, ey1) in chosen_edges:
        win_len = min(edge_len * 0.55, 1.85)
        if win_len < 0.5:
            continue
        mx = 0.5 * (ex0 + ex1)
        my = 0.5 * (ey0 + ey1)
        ux = (ex1 - ex0) / edge_len
        uy = (ey1 - ey0) / edge_len
        wx0, wy0 = mx - 0.5 * win_len * ux, my - 0.5 * win_len * uy
        wx1, wy1 = mx + 0.5 * win_len * ux, my + 0.5 * win_len * uy

        parts.append(
            f'<line x1="{wx0:.4f}" y1="{wy0:.4f}" x2="{wx1:.4f}" y2="{wy1:.4f}" '
            f'stroke="#070d19" stroke-width="0.23" stroke-linecap="butt" />'
        )
        parts.append(
            f'<line x1="{wx0:.4f}" y1="{wy0:.4f}" x2="{wx1:.4f}" y2="{wy1:.4f}" '
            f'stroke="#94a3b8" stroke-width="0.16" stroke-linecap="butt" />'
        )
        parts.append(
            f'<line x1="{wx0:.4f}" y1="{wy0:.4f}" x2="{wx1:.4f}" y2="{wy1:.4f}" '
            f'stroke="{glaze_color}" stroke-width="0.065" stroke-linecap="butt" />'
        )


def render_svg(
    brief: DesignBrief,
    layout: LayoutResult,
    audit: AuditReport | None = None,
    doorways: Sequence[Doorway] | None = None,
    *,
    show_dimensions: bool = True,
    show_adjacency: bool = True,
    show_labels: bool = True,
) -> str:
    """Render a DesignBrief and LayoutResult as a standalone dark architectural CAD SVG."""
    min_x, min_y, max_x, max_y = brief.bounding_box
    pad_x = 1.65
    pad_y = 1.85
    vx = min_x - pad_x
    vy = min_y - pad_y
    vw = (max_x - min_x) + pad_x * 2
    vh = (max_y - min_y) + pad_y * 2

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vx:.3f} {vy:.3f} {vw:.3f} {vh:.3f}" '
        f'style="background:#070d19;font-family:{FONT_SANS};">',
        "<defs>",
        '  <pattern id="cad-grid-minor" width="0.5" height="0.5" patternUnits="userSpaceOnUse">',
        '    <path d="M 0.5 0 L 0 0 0 0.5" fill="none" stroke="#101c33" stroke-width="0.015" />',
        "  </pattern>",
        '  <pattern id="cad-grid-major" width="1.0" height="1.0" patternUnits="userSpaceOnUse">',
        '    <rect width="1.0" height="1.0" fill="url(#cad-grid-minor)" />',
        '    <path d="M 1.0 0 L 0 0 0 1.0" fill="none" stroke="#162744" stroke-width="0.025" />',
        "  </pattern>",
        '  <pattern id="wet-hatch" width="0.36" height="0.36" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">',
        '    <line x1="0" y1="0" x2="0" y2="0.36" stroke="#2dd4bf" stroke-width="0.022" opacity="0.14" />',
        "  </pattern>",
        "</defs>",
        f'<rect x="{vx:.3f}" y="{vy:.3f}" width="{vw:.3f}" height="{vh:.3f}" fill="#070d19" />',
        '<g class="cad-layer" data-layer="grid">',
        f'  <rect x="{min_x - 0.6:.3f}" y="{min_y - 0.6:.3f}" width="{(max_x - min_x) + 1.2:.3f}" '
        f'height="{(max_y - min_y) + 1.2:.3f}" fill="url(#cad-grid-major)" />',
        "</g>",
    ]

    # 1. Room zone fills
    parts.append('<g class="cad-layer" data-layer="rooms">')
    for placed in layout.placed_rooms:
        r = placed.rect
        fill = TYPE_FILLS.get(placed.spec.room_type.lower(), TYPE_FILLS["generic"])
        parts.append(
            f'  <rect x="{r.x0:.4f}" y="{r.y0:.4f}" width="{r.width:.4f}" height="{r.height:.4f}" '
            f'fill="{fill}" fill-opacity="0.90" />'
        )
        if placed.spec.room_type.lower() == "bathroom":
            parts.append(
                f'  <rect x="{r.x0:.4f}" y="{r.y0:.4f}" width="{r.width:.4f}" height="{r.height:.4f}" '
                f'fill="url(#wet-hatch)" />'
            )
    parts.append("</g>")

    # 2. Architectural walls (double-line interior partitions + thick exterior structural walls + windows)
    audit_map = {r.id: r for r in audit.room_audits} if audit else {}
    parts.append('<g class="cad-layer" data-layer="walls">')
    for placed in layout.placed_rooms:
        r = placed.rect
        parts.append(
            f'  <rect x="{r.x0:.4f}" y="{r.y0:.4f}" width="{r.width:.4f}" height="{r.height:.4f}" '
            f'fill="none" stroke="#94a3b8" stroke-width="0.13" />'
        )
    for placed in layout.placed_rooms:
        r = placed.rect
        parts.append(
            f'  <rect x="{r.x0:.4f}" y="{r.y0:.4f}" width="{r.width:.4f}" height="{r.height:.4f}" '
            f'fill="none" stroke="#1e293b" stroke-width="0.06" />'
        )

    bpts = " ".join(f"{x:.4f},{y:.4f}" for x, y in brief.boundary)
    parts.append(
        f'  <polygon points="{bpts}" fill="none" stroke="#e2e8f0" stroke-width="0.22" stroke-linejoin="miter" />'
    )
    parts.append(
        f'  <polygon points="{bpts}" fill="none" stroke="#334155" stroke-width="0.10" stroke-linejoin="miter" />'
    )

    for placed in layout.placed_rooms:
        if placed.spec.exterior_window:
            ra = audit_map.get(placed.spec.id)
            ext_ok = ra.exterior_window_ok if ra is not None else True
            _render_exterior_windows(parts, placed.rect, brief.bounding_box, ext_ok)
    parts.append("</g>")

    # 3. Doorways and swing arcs
    placed_map = layout.by_id()
    parts.append('<g class="cad-layer" data-layer="doorways">')
    if doorways:
        for door in doorways:
            _render_doorway(parts, door, placed_map)
    parts.append("</g>")

    # 4. Adjacency graph overlay
    if show_adjacency:
        parts.append('<g class="cad-layer" data-layer="adjacency">')
        if audit is not None:
            for adj in audit.adjacency_audits:
                if adj.room_a not in placed_map or adj.room_b not in placed_map:
                    continue
                c1 = placed_map[adj.room_a].rect.center
                c2 = placed_map[adj.room_b].rect.center
                color = "#22c55e" if adj.satisfied else "#ef4444"
                dash = "" if adj.satisfied else ' stroke-dasharray="0.16 0.11"'
                parts.append(
                    f'  <line x1="{c1[0]:.4f}" y1="{c1[1]:.4f}" x2="{c2[0]:.4f}" y2="{c2[1]:.4f}" '
                    f'stroke="{color}" stroke-width="0.042"{dash} opacity="0.86" />'
                )
            linked_ids = {a.room_a for a in audit.adjacency_audits} | {a.room_b for a in audit.adjacency_audits}
            for rid in sorted(linked_ids):
                if rid in placed_map:
                    cx, cy = placed_map[rid].rect.center
                    parts.append(
                        f'  <circle cx="{cx:.4f}" cy="{cy:.4f}" r="0.085" '
                        f'fill="#070d19" stroke="#38bdf8" stroke-width="0.035" opacity="0.9" />'
                    )
        else:
            for room_a, room_b in brief.adjacencies:
                if room_a not in placed_map or room_b not in placed_map:
                    continue
                c1 = placed_map[room_a].rect.center
                c2 = placed_map[room_b].rect.center
                parts.append(
                    f'  <line x1="{c1[0]:.4f}" y1="{c1[1]:.4f}" x2="{c2[0]:.4f}" y2="{c2[1]:.4f}" '
                    f'stroke="#38bdf8" stroke-width="0.04" stroke-dasharray="0.14 0.10" opacity="0.8" />'
                )
        parts.append("</g>")

    # 5. Exterior dimension chains
    if show_dimensions:
        parts.append('<g class="cad-layer" data-layer="dimensions">')
        top_bays = _bay_segments_along_edge(layout.placed_rooms, "top", brief.bounding_box)
        bottom_bays = _bay_segments_along_edge(layout.placed_rooms, "bottom", brief.bounding_box)
        left_bays = _bay_segments_along_edge(layout.placed_rooms, "left", brief.bounding_box)
        right_bays = _bay_segments_along_edge(layout.placed_rooms, "right", brief.bounding_box)

        if len(top_bays) > 1:
            _render_dimension_chain(parts, top_bays, "horizontal", min_y - 0.52, min_y, -0.22)
        if len(bottom_bays) > 1 and bottom_bays != top_bays:
            _render_dimension_chain(parts, bottom_bays, "horizontal", max_y + 0.48, max_y, 0.22)
            _render_dimension_chain(parts, [(min_x, max_x)], "horizontal", max_y + 0.96, max_y, 0.22)
        else:
            _render_dimension_chain(parts, [(min_x, max_x)], "horizontal", max_y + 0.56, max_y, 0.22)

        if len(left_bays) > 1:
            _render_dimension_chain(parts, left_bays, "vertical", min_x - 0.52, min_x, -0.22)
        if len(right_bays) > 1 and right_bays != left_bays:
            _render_dimension_chain(parts, right_bays, "vertical", max_x + 0.48, max_x, 0.22)
            _render_dimension_chain(parts, [(min_y, max_y)], "vertical", max_x + 0.96, max_x, 0.22)
        else:
            _render_dimension_chain(parts, [(min_y, max_y)], "vertical", max_x + 0.56, max_x, 0.22)
        parts.append("</g>")

    # 6. Room labels and area metrics
    if show_labels:
        parts.append('<g class="cad-layer" data-layer="labels">')
        for placed in layout.placed_rooms:
            r = placed.rect
            cx, cy = r.center
            label_text = placed.spec.label
            label = escape(label_text)
            realized = placed.realized_area
            target = placed.spec.target_area

            min_dim = min(r.width, r.height)
            max_chars = max(len(label_text) + (4 if placed.spec.exterior_window else 0), 1)
            width_fit_title = (r.width * 0.84) / (max_chars * 0.56)
            title_sz = max(0.16, min(0.30, min_dim * 0.145, width_fit_title))
            sub_sz = max(0.13, title_sz * 0.72)
            dim_sz = max(0.12, title_sz * 0.65)

            show_dims_text = r.height >= 1.50 and r.width >= 1.45
            y_title = cy - (0.20 if show_dims_text else 0.13)
            y_sub = cy + (0.04 if show_dims_text else 0.14)
            y_dims = cy + 0.27

            ext_tag = " [W]" if placed.spec.exterior_window else ""
            if placed.spec.id in audit_map:
                ra = audit_map[placed.spec.id]
                sub = f"{realized:.1f} / {target:.1f} m² ({ra.area_error_pct:.1f}%)"
                ext_color = "#38bdf8" if ra.exterior_window_ok else "#f87171"
            else:
                sub = f"{realized:.1f} / {target:.1f} m²"
                ext_color = "#cbd5e1"

            parts.append(
                f'  <text x="{cx:.4f}" y="{y_title:.4f}" fill="#f8fafc" '
                f'font-size="{title_sz:.3f}" font-weight="600" text-anchor="middle" dominant-baseline="central">'
                f'{label}<tspan fill="{ext_color}" font-family="{FONT_MONO}" font-size="{sub_sz:.3f}">{ext_tag}</tspan></text>'
            )
            parts.append(
                f'  <text x="{cx:.4f}" y="{y_sub:.4f}" fill="#cbd5e1" '
                f'font-family="{FONT_MONO}" font-size="{sub_sz:.3f}" text-anchor="middle" dominant-baseline="central">{sub}</text>'
            )
            if show_dims_text:
                parts.append(
                    f'  <text x="{cx:.4f}" y="{y_dims:.4f}" fill="#94a3b8" '
                    f'font-family="{FONT_MONO}" font-size="{dim_sz:.3f}" text-anchor="middle" dominant-baseline="central">'
                    f'{r.width:.2f} × {r.height:.2f} m</text>'
                )
        parts.append("</g>")

    # 7. Blueprint header and 2m scale bar chrome
    parts.append('<g class="cad-layer" data-layer="chrome">')
    header_y = min_y - 1.28
    parts.append(
        f'  <text x="{min_x:.4f}" y="{header_y:.4f}" fill="#94a3b8" '
        f'font-family="{FONT_MONO}" font-size="0.23" font-weight="600" letter-spacing="0.03">'
        f'{escape(brief.name.upper())} · {escape(layout.orientation_used.upper())}</text>'
    )
    bar_y = max_y + 1.44
    bar_h = 0.08
    parts.append(
        f'  <rect x="{min_x:.4f}" y="{bar_y:.4f}" width="1.0" height="{bar_h:.3f}" fill="#cbd5e1" stroke="#64748b" stroke-width="0.02" />'
    )
    parts.append(
        f'  <rect x="{min_x + 1.0:.4f}" y="{bar_y:.4f}" width="1.0" height="{bar_h:.3f}" fill="#1e293b" stroke="#64748b" stroke-width="0.02" />'
    )
    for step_m in (0, 1, 2):
        parts.append(
            f'  <text x="{min_x + step_m:.4f}" y="{bar_y + 0.24:.4f}" fill="#94a3b8" '
            f'font-family="{FONT_MONO}" font-size="0.18" text-anchor="middle">{step_m}m</text>'
        )
    parts.append("</g>")

    parts.append("</svg>")
    return "\n".join(parts)
