"""Constraint-audit scorer for generated room layouts."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Literal, Sequence

from .brief import DesignBrief
from .partitioner import LayoutResult, PlacedRoom, Rect

EPS = 1e-6
DOOR_ALIGN_EPS = 1e-4


def _overlap_1d(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def shared_wall_segment(
    a: Rect,
    b: Rect,
    eps: float = EPS,
) -> tuple[Literal["horizontal", "vertical"], float, float, float] | None:
    """
    Return `(axis, wall_coord, seg_start, seg_end)` for the shared wall between two rectangles.

    For a vertical wall, `wall_coord` is the shared x-coordinate and `[seg_start, seg_end]` is the y-range.
    For a horizontal wall, `wall_coord` is the shared y-coordinate and `[seg_start, seg_end]` is the x-range.
    Returns `None` if the rectangles do not share a positive-length boundary segment.
    """
    if abs(a.x1 - b.x0) <= eps or abs(b.x1 - a.x0) <= eps:
        wall_x = 0.5 * (a.x1 + b.x0) if abs(a.x1 - b.x0) <= eps else 0.5 * (b.x1 + a.x0)
        seg_start = max(a.y0, b.y0)
        seg_end = min(a.y1, b.y1)
        if seg_end - seg_start > eps:
            return ("vertical", wall_x, seg_start, seg_end)
    if abs(a.y1 - b.y0) <= eps or abs(b.y1 - a.y0) <= eps:
        wall_y = 0.5 * (a.y1 + b.y0) if abs(a.y1 - b.y0) <= eps else 0.5 * (b.y1 + a.y0)
        seg_start = max(a.x0, b.x0)
        seg_end = min(a.x1, b.x1)
        if seg_end - seg_start > eps:
            return ("horizontal", wall_y, seg_start, seg_end)
    return None


def shared_boundary_length(a: Rect, b: Rect, eps: float = EPS) -> float:
    """Return length of shared edge segment between two axis-aligned rectangles."""
    seg = shared_wall_segment(a, b, eps=eps)
    if seg is None:
        return 0.0
    return seg[3] - seg[2]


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
class Doorway:
    room_a: str
    room_b: str
    x0: float
    y0: float
    x1: float
    y1: float
    width: float
    orientation: Literal["horizontal", "vertical"]
    required_adjacency: bool = False

    @property
    def center(self) -> tuple[float, float]:
        return (0.5 * (self.x0 + self.x1), 0.5 * (self.y0 + self.y1))

    def to_dict(self) -> dict:
        return {
            "roomA": self.room_a,
            "roomB": self.room_b,
            "x0": round(self.x0, 4),
            "y0": round(self.y0, 4),
            "x1": round(self.x1, 4),
            "y1": round(self.y1, 4),
            "width": round(self.width, 4),
            "orientation": self.orientation,
            "requiredAdjacency": self.required_adjacency,
        }


def is_valid_doorway(
    doorway: Doorway,
    placed_map: dict[str, PlacedRoom],
    min_door_width: float,
    eps: float = DOOR_ALIGN_EPS,
) -> bool:
    """Verify that a doorway sits cleanly on a sufficiently long shared wall between two rooms."""
    if doorway.room_a == doorway.room_b:
        return False
    if doorway.room_a not in placed_map or doorway.room_b not in placed_map:
        return False

    seg = shared_wall_segment(placed_map[doorway.room_a].rect, placed_map[doorway.room_b].rect, eps=EPS)
    if seg is None:
        return False

    axis, coord, seg_start, seg_end = seg
    if (seg_end - seg_start) + EPS < min_door_width:
        return False
    if doorway.orientation != axis:
        return False

    if axis == "vertical":
        if abs(doorway.x0 - coord) > eps or abs(doorway.x1 - coord) > eps:
            return False
        d0, d1 = min(doorway.y0, doorway.y1), max(doorway.y0, doorway.y1)
    else:
        if abs(doorway.y0 - coord) > eps or abs(doorway.y1 - coord) > eps:
            return False
        d0, d1 = min(doorway.x0, doorway.x1), max(doorway.x0, doorway.x1)

    if d0 < seg_start - eps or d1 > seg_end + eps:
        return False

    door_len = d1 - d0
    if door_len + EPS < min_door_width or doorway.width + EPS < min_door_width:
        return False
    if abs(door_len - doorway.width) > 1e-3:
        return False
    return True


def identify_entry_zones(brief: DesignBrief) -> list[str]:
    """Select primary entry/living zone room IDs as BFS circulation origins."""
    entry_matches = [
        r
        for r in brief.rooms
        if r.room_type.lower() in {"entry", "foyer", "vestibule"}
        or any(tok in r.id.lower() for tok in ("entry", "foyer", "vestibule"))
        or any(tok in r.label.lower() for tok in ("entry", "foyer", "vestibule"))
    ]
    if entry_matches:
        return [entry_matches[0].id]

    living_matches = [
        r
        for r in brief.rooms
        if r.room_type.lower() == "living"
        or "living" in r.id.lower()
        or "living" in r.label.lower()
    ]
    if living_matches:
        primary = max(living_matches, key=lambda r: (r.target_area, r.id))
        return [primary.id]

    hall_matches = [
        r
        for r in brief.rooms
        if r.room_type.lower() in {"hallway", "corridor"}
    ]
    if hall_matches:
        primary = max(hall_matches, key=lambda r: (r.target_area, r.id))
        return [primary.id]

    largest = max(brief.rooms, key=lambda r: (r.target_area, r.id))
    return [largest.id]


@dataclass(frozen=True)
class ReachabilityAudit:
    entry_zones: list[str]
    reachable_rooms: list[str]
    unreachable_rooms: list[str]
    all_reachable: bool
    valid_doorway_count: int
    invalid_doorway_count: int
    distances: dict[str, int]

    def to_dict(self) -> dict:
        return {
            "entryZones": list(self.entry_zones),
            "reachableRooms": list(self.reachable_rooms),
            "unreachableRooms": list(self.unreachable_rooms),
            "allReachable": self.all_reachable,
            "validDoorwayCount": self.valid_doorway_count,
            "invalidDoorwayCount": self.invalid_doorway_count,
            "distances": dict(self.distances),
        }


def audit_reachability(
    brief: DesignBrief,
    layout: LayoutResult,
    doorways: Sequence[Doorway] | None = None,
    start_rooms: Sequence[str] | None = None,
) -> ReachabilityAudit:
    """Run BFS circulation reachability from entry/living zones across valid shared-wall doorways."""
    placed_map = layout.by_id()

    if doorways is None:
        candidate_doors: list[Doorway] = []
        placed_list = layout.placed_rooms
        for i in range(len(placed_list)):
            for j in range(i + 1, len(placed_list)):
                a = placed_list[i]
                b = placed_list[j]
                seg = shared_wall_segment(a.rect, b.rect, eps=EPS)
                if seg is None:
                    continue
                axis, coord, seg_start, seg_end = seg
                seg_len = seg_end - seg_start
                if seg_len + EPS < brief.door_overlap_min:
                    continue
                door_w = min(max(brief.door_overlap_min, 0.9), seg_len)
                mid = 0.5 * (seg_start + seg_end)
                d0 = mid - 0.5 * door_w
                d1 = mid + 0.5 * door_w
                if axis == "vertical":
                    x0, y0, x1, y1 = coord, d0, coord, d1
                else:
                    x0, y0, x1, y1 = d0, coord, d1, coord
                candidate_doors.append(
                    Doorway(
                        room_a=a.spec.id,
                        room_b=b.spec.id,
                        x0=x0,
                        y0=y0,
                        x1=x1,
                        y1=y1,
                        width=door_w,
                        orientation=axis,
                        required_adjacency=False,
                    )
                )
    else:
        candidate_doors = list(doorways)

    adj_graph: dict[str, set[str]] = {r.id: set() for r in brief.rooms}
    valid_count = 0
    invalid_count = 0
    for door in candidate_doors:
        if is_valid_doorway(door, placed_map, brief.door_overlap_min):
            valid_count += 1
            adj_graph.setdefault(door.room_a, set()).add(door.room_b)
            adj_graph.setdefault(door.room_b, set()).add(door.room_a)
        else:
            invalid_count += 1

    entry_zones = list(start_rooms) if start_rooms is not None else identify_entry_zones(brief)
    distances: dict[str, int] = {}
    queue: deque[str] = deque()
    for root in entry_zones:
        if root in placed_map and root not in distances:
            distances[root] = 0
            queue.append(root)

    while queue:
        current = queue.popleft()
        for neighbor in sorted(adj_graph.get(current, ())):
            if neighbor not in distances:
                distances[neighbor] = distances[current] + 1
                queue.append(neighbor)

    reachable = [r.id for r in brief.rooms if r.id in distances]
    unreachable = [r.id for r in brief.rooms if r.id not in distances]
    return ReachabilityAudit(
        entry_zones=entry_zones,
        reachable_rooms=reachable,
        unreachable_rooms=unreachable,
        all_reachable=len(unreachable) == 0,
        valid_doorway_count=valid_count,
        invalid_doorway_count=invalid_count,
        distances=distances,
    )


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
    reachability: ReachabilityAudit | None = None
    non_rectangular_boundary: bool = False
    bounding_box_fallback: bool = False
    warnings: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        payload = {
            "meanAreaErrorPct": round(self.mean_area_error_pct, 3),
            "maxAreaErrorPct": round(self.max_area_error_pct, 3),
            "adjacencySatisfied": self.adjacency_satisfied_count,
            "adjacencyTotal": self.adjacency_total_count,
            "exteriorSatisfied": self.exterior_satisfied_count,
            "exteriorRequired": self.exterior_required_count,
            "totalOverlapArea": round(self.total_overlap_area, 6),
            "coverageRatio": round(self.coverage_ratio, 4),
            "compositeScore": round(self.composite_score, 2),
            "nonRectangularBoundary": self.non_rectangular_boundary,
            "boundingBoxFallback": self.bounding_box_fallback,
            "warnings": list(self.warnings),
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
        if self.reachability is not None:
            payload["reachability"] = self.reachability.to_dict()
        return payload


def audit_layout(
    brief: DesignBrief,
    layout: LayoutResult,
    doorways: Sequence[Doorway] | None = None,
) -> AuditReport:
    """Audit area accuracy, adjacencies, exterior window edges, overlap, coverage, and reachability."""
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
    reachability = audit_reachability(brief, layout, doorways=doorways)

    non_rectangular = not brief.is_rectangular
    warnings: list[str] = []
    if non_rectangular:
        min_x, min_y, max_x, max_y = bbox
        warnings.append(
            f"Non-rectangular boundary polygon is not yet supported by the solver; "
            f"partitioned using its axis-aligned bounding box "
            f"({max_x - min_x:.1f} x {max_y - min_y:.1f} m, {brief.bounding_box_area:.1f} m² "
            f"vs {brief.boundary_area:.1f} m² polygon area)."
        )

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
        reachability=reachability,
        non_rectangular_boundary=non_rectangular,
        bounding_box_fallback=non_rectangular,
        warnings=tuple(warnings),
    )
