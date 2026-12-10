"""Constraint-audit scorer for generated room layouts."""

from __future__ import annotations

from dataclasses import dataclass

from .brief import DesignBrief
from .partitioner import LayoutResult, Rect

EPS = 1e-6


def _overlap_1d(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def shared_boundary_length(a: Rect, b: Rect, eps: float = EPS) -> float:
    """Return length of shared edge segment between two axis-aligned rectangles."""
    if abs(a.x1 - b.x0) <= eps or abs(b.x1 - a.x0) <= eps:
        return _overlap_1d(a.y0, a.y1, b.y0, b.y1)
    if abs(a.y1 - b.y0) <= eps or abs(b.y1 - a.y0) <= eps:
        return _overlap_1d(a.x0, a.x1, b.x0, b.x1)
    return 0.0


def intersection_area(a: Rect, b: Rect) -> float:
    """Return 2D overlap area between two axis-aligned rectangles."""
    ox = _overlap_1d(a.x0, a.x1, b.x0, b.x1)
    oy = _overlap_1d(a.y0, a.y1, b.y0, b.y1)
    return ox * oy


def exterior_contact_length(rect: Rect, bbox: tuple[float, float, float, float], eps: float = EPS) -> float:
    """Return total perimeter length along the outer bounding box edges."""
    min_x, min_y, max_x, max_y = bbox
    contact = 0.0
    if abs(rect.x0 - min_x) <= eps:
        contact += rect.height
    if abs(rect.x1 - max_x) <= eps:
        contact += rect.height
    if abs(rect.y0 - min_y) <= eps:
        contact += rect.width
    if abs(rect.y1 - max_y) <= eps:
        contact += rect.width
    return contact


@dataclass(frozen=True)
class RoomAudit:
    id: str
    label: str
    target_area: float
    realized_area: float
    area_error_pct: float
    min_dimension: float
    min_width_ok: bool
    exterior_window_required: bool
    exterior_contact_m: float
    exterior_window_ok: bool


@dataclass(frozen=True)
class AdjacencyAudit:
    room_a: str
    room_b: str
    shared_length_m: float
    satisfied: bool


@dataclass(frozen=True)
class AuditReport:
    room_audits: list[RoomAudit]
    adjacency_audits: list[AdjacencyAudit]
    mean_area_error_pct: float
    max_area_error_pct: float
    adjacency_satisfied_count: int
    adjacency_total_count: int
    exterior_satisfied_count: int
    exterior_required_count: int
    total_overlap_area: float
    coverage_ratio: float
    composite_score: float

    def to_dict(self) -> dict:
        return {
            "meanAreaErrorPct": round(self.mean_area_error_pct, 3),
            "maxAreaErrorPct": round(self.max_area_error_pct, 3),
            "adjacencySatisfied": self.adjacency_satisfied_count,
            "adjacencyTotal": self.adjacency_total_count,
            "exteriorSatisfied": self.exterior_satisfied_count,
            "exteriorRequired": self.exterior_required_count,
            "totalOverlapArea": round(self.total_overlap_area, 6),
            "coverageRatio": round(self.coverage_ratio, 4),
            "compositeScore": round(self.composite_score, 2),
            "rooms": [
                {
                    "id": r.id,
                    "label": r.label,
                    "targetArea": round(r.target_area, 3),
                    "realizedArea": round(r.realized_area, 3),
                    "areaErrorPct": round(r.area_error_pct, 2),
                    "minDimension": round(r.min_dimension, 3),
                    "minWidthOk": r.min_width_ok,
                    "exteriorWindowRequired": r.exterior_window_required,
                    "exteriorContactM": round(r.exterior_contact_m, 3),
                    "exteriorWindowOk": r.exterior_window_ok,
                }
                for r in self.room_audits
            ],
            "adjacencies": [
                {
                    "roomA": a.room_a,
                    "roomB": a.room_b,
                    "sharedLengthM": round(a.shared_length_m, 3),
                    "satisfied": a.satisfied,
                }
                for a in self.adjacency_audits
            ],
        }


def audit_layout(brief: DesignBrief, layout: LayoutResult) -> AuditReport:
    """Audit area accuracy, adjacencies, exterior window edges, overlap, and coverage."""
    bbox = brief.bounding_box
    placed_map = layout.by_id()

    room_audits: list[RoomAudit] = []
    for spec in brief.rooms:
        placed = placed_map[spec.id]
        realized = placed.realized_area
        err_pct = abs(realized - spec.target_area) / spec.target_area * 100.0
        min_dim = min(placed.rect.width, placed.rect.height)
        ext_contact = exterior_contact_length(placed.rect, bbox)
        ext_ok = (not spec.exterior_window) or (ext_contact >= brief.door_overlap_min - EPS)
        room_audits.append(
            RoomAudit(
                id=spec.id,
                label=spec.label,
                target_area=spec.target_area,
                realized_area=realized,
                area_error_pct=err_pct,
                min_dimension=min_dim,
                min_width_ok=min_dim + EPS >= spec.min_width,
                exterior_window_required=spec.exterior_window,
                exterior_contact_m=ext_contact,
                exterior_window_ok=ext_ok,
            )
        )

    adj_audits: list[AdjacencyAudit] = []
    for room_a, room_b in brief.adjacencies:
        shared = shared_boundary_length(placed_map[room_a].rect, placed_map[room_b].rect)
        adj_audits.append(
            AdjacencyAudit(
                room_a=room_a,
                room_b=room_b,
                shared_length_m=shared,
                satisfied=shared + EPS >= brief.door_overlap_min,
            )
        )

    overlap_total = 0.0
    placed_list = layout.placed_rooms
    for i in range(len(placed_list)):
        for j in range(i + 1, len(placed_list)):
            overlap_total += intersection_area(placed_list[i].rect, placed_list[j].rect)

    realized_sum = sum(p.realized_area for p in placed_list)
    coverage = realized_sum / brief.boundary_area if brief.boundary_area > 0 else 0.0

    mean_err = sum(r.area_error_pct for r in room_audits) / len(room_audits)
    max_err = max(r.area_error_pct for r in room_audits)

    adj_sat = sum(1 for a in adj_audits if a.satisfied)
    adj_tot = len(adj_audits)
    ext_req_rooms = [r for r in room_audits if r.exterior_window_required]
    ext_sat = sum(1 for r in ext_req_rooms if r.exterior_window_ok)
    ext_req = len(ext_req_rooms)

    adj_score = (adj_sat / adj_tot) if adj_tot else 1.0
    ext_score = (ext_sat / ext_req) if ext_req else 1.0
    area_score = max(0.0, 1.0 - mean_err / 25.0)
    overlap_penalty = min(1.0, overlap_total / max(brief.boundary_area, 1.0))

    composite = max(0.0, (0.4 * adj_score + 0.3 * ext_score + 0.3 * area_score - overlap_penalty) * 100.0)

    return AuditReport(
        room_audits=room_audits,
        adjacency_audits=adj_audits,
        mean_area_error_pct=mean_err,
        max_area_error_pct=max_err,
        adjacency_satisfied_count=adj_sat,
        adjacency_total_count=adj_tot,
        exterior_satisfied_count=ext_sat,
        exterior_required_count=ext_req,
        total_overlap_area=overlap_total,
        coverage_ratio=coverage,
        composite_score=composite,
    )
