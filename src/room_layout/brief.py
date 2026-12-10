"""Design-brief parser and validator for room layout synthesis."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


def polygon_area(polygon: list[tuple[float, float]]) -> float:
    """Compute unsigned area of a simple polygon using the shoelace formula."""
    if len(polygon) < 3:
        return 0.0
    total = 0.0
    n = len(polygon)
    for i in range(n):
        x1, y1 = polygon[i]
        x2, y2 = polygon[(i + 1) % n]
        total += x1 * y2 - x2 * y1
    return abs(0.5 * total)


@dataclass(frozen=True)
class RoomSpec:
    id: str
    label: str
    room_type: str
    target_area: float
    exterior_window: bool = False
    min_width: float = 1.5


@dataclass(frozen=True)
class DesignBrief:
    name: str
    boundary: list[tuple[float, float]]
    rooms: list[RoomSpec]
    adjacencies: list[tuple[str, str]]
    door_overlap_min: float = 0.85

    @property
    def boundary_area(self) -> float:
        return polygon_area(self.boundary)

    @property
    def bounding_box(self) -> tuple[float, float, float, float]:
        xs = [p[0] for p in self.boundary]
        ys = [p[1] for p in self.boundary]
        return min(xs), min(ys), max(xs), max(ys)

    @property
    def bounding_box_area(self) -> float:
        min_x, min_y, max_x, max_y = self.bounding_box
        return max(0.0, max_x - min_x) * max(0.0, max_y - min_y)

    @property
    def is_rectangular(self) -> bool:
        bbox_area = self.bounding_box_area
        if bbox_area <= 1e-6:
            return False
        return abs(self.boundary_area - bbox_area) <= 1e-4 * max(1.0, bbox_area)

    @property
    def total_target_area(self) -> float:
        return sum(r.target_area for r in self.rooms)


class BriefValidationError(ValueError):
    """Raised when a design brief JSON payload fails schema or geometric validation."""


def parse_brief(data: dict[str, Any]) -> DesignBrief:
    """Parse and validate a design-brief dictionary into a DesignBrief."""
    if not isinstance(data, dict):
        raise BriefValidationError("Brief root must be a JSON object.")

    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        raise BriefValidationError("Brief 'name' must be a non-empty string.")

    raw_boundary = data.get("boundary")
    if not isinstance(raw_boundary, list) or len(raw_boundary) < 4:
        raise BriefValidationError("Brief 'boundary' must be a polygon with at least 4 vertices.")

    boundary: list[tuple[float, float]] = []
    for idx, pt in enumerate(raw_boundary):
        if (
            not isinstance(pt, (list, tuple))
            or len(pt) != 2
            or not all(isinstance(v, (int, float)) for v in pt)
        ):
            raise BriefValidationError(f"boundary[{idx}] must be a numeric [x, y] pair.")
        boundary.append((float(pt[0]), float(pt[1])))

    if polygon_area(boundary) <= 1e-6:
        raise BriefValidationError("Boundary polygon must have positive area.")

    raw_rooms = data.get("rooms")
    if not isinstance(raw_rooms, list) or not raw_rooms:
        raise BriefValidationError("Brief 'rooms' must be a non-empty list.")

    rooms: list[RoomSpec] = []
    seen_ids: set[str] = set()
    for idx, item in enumerate(raw_rooms):
        if not isinstance(item, dict):
            raise BriefValidationError(f"rooms[{idx}] must be an object.")
        rid = item.get("id")
        if not isinstance(rid, str) or not rid.strip():
            raise BriefValidationError(f"rooms[{idx}].id must be a non-empty string.")
        if rid in seen_ids:
            raise BriefValidationError(f"Duplicate room id '{rid}'.")
        seen_ids.add(rid)

        label = item.get("label") or rid
        room_type = item.get("type") or "generic"
        target_area = item.get("targetArea")
        if not isinstance(target_area, (int, float)) or target_area <= 0:
            raise BriefValidationError(f"rooms[{idx}].targetArea must be a positive number.")

        exterior_window = bool(item.get("exteriorWindow", False))
        min_width = float(item.get("minWidth", 1.5))
        if min_width <= 0:
            raise BriefValidationError(f"rooms[{idx}].minWidth must be positive.")

        rooms.append(
            RoomSpec(
                id=rid,
                label=str(label),
                room_type=str(room_type),
                target_area=float(target_area),
                exterior_window=exterior_window,
                min_width=min_width,
            )
        )

    raw_adj = data.get("adjacencies", [])
    if not isinstance(raw_adj, list):
        raise BriefValidationError("Brief 'adjacencies' must be a list of [roomA, roomB] pairs.")

    adjacencies: list[tuple[str, str]] = []
    for idx, pair in enumerate(raw_adj):
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise BriefValidationError(f"adjacencies[{idx}] must be a 2-element pair.")
        a, b = pair[0], pair[1]
        if a not in seen_ids or b not in seen_ids:
            raise BriefValidationError(f"adjacencies[{idx}] references unknown room id: {pair}.")
        if a == b:
            raise BriefValidationError(f"adjacencies[{idx}] cannot link a room to itself ('{a}').")
        adjacencies.append((a, b))

    door_overlap_min = float(data.get("doorOverlapMin", 0.85))
    if door_overlap_min <= 0:
        raise BriefValidationError("Brief 'doorOverlapMin' must be positive.")

    return DesignBrief(
        name=name.strip(),
        boundary=boundary,
        rooms=rooms,
        adjacencies=adjacencies,
        door_overlap_min=door_overlap_min,
    )


def load_brief(path: str | Path) -> DesignBrief:
    """Load and parse a design-brief JSON file from disk."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return parse_brief(raw)
