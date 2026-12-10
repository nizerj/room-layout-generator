"""Baseline v0 horizontal/vertical strip-slicing room partitioner."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

from .brief import DesignBrief, RoomSpec

OrientationMode = Literal["auto", "horizontal", "vertical"]


@dataclass(frozen=True)
class Rect:
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def width(self) -> float:
        return max(0.0, self.x1 - self.x0)

    @property
    def height(self) -> float:
        return max(0.0, self.y1 - self.y0)

    @property
    def area(self) -> float:
        return self.width * self.height

    @property
    def center(self) -> tuple[float, float]:
        return (0.5 * (self.x0 + self.x1), 0.5 * (self.y0 + self.y1))


@dataclass(frozen=True)
class PlacedRoom:
    spec: RoomSpec
    rect: Rect

    @property
    def realized_area(self) -> float:
        return self.rect.area


@dataclass(frozen=True)
class LayoutResult:
    orientation_used: str
    strip_count: int
    placed_rooms: list[PlacedRoom]

    def by_id(self) -> dict[str, PlacedRoom]:
        return {p.spec.id: p for p in self.placed_rooms}


def _choose_strip_count(n_rooms: int) -> int:
    if n_rooms <= 2:
        return 1
    return max(2, math.ceil(math.sqrt(n_rooms)))


def _partition_into_balanced_strips(rooms: list[RoomSpec], strip_count: int) -> list[list[RoomSpec]]:
    """Group rooms in order into `strip_count` contiguous slices with balanced area sums."""
    total_area = sum(r.target_area for r in rooms)
    target_per_strip = total_area / strip_count
    strips: list[list[RoomSpec]] = []
    current: list[RoomSpec] = []
    current_sum = 0.0

    for idx, room in enumerate(rooms):
        remaining_rooms = len(rooms) - idx
        remaining_strips = strip_count - len(strips)
        current.append(room)
        current_sum += room.target_area

        if remaining_strips > 1 and (
            current_sum >= target_per_strip or remaining_rooms == remaining_strips
        ):
            strips.append(current)
            current = []
            current_sum = 0.0

    if current:
        strips.append(current)
    return strips


def partition_strip_v0(
    brief: DesignBrief,
    orientation: OrientationMode = "auto",
) -> LayoutResult:
    """
    Partition the outer boundary bounding box using a two-level strip-slicing scheme.

    Baseline v0 scales room target areas proportionally to fill the outer bounding box,
    groups rooms into balanced strips, and subdivides each strip along the orthogonal axis.
    """
    min_x, min_y, max_x, max_y = brief.bounding_box
    box_w = max_x - min_x
    box_h = max_y - min_y

    if orientation == "auto":
        chosen = "horizontal" if box_h >= box_w * 0.7 else "vertical"
    elif orientation in ("horizontal", "vertical"):
        chosen = orientation
    else:
        raise ValueError(f"Unsupported orientation '{orientation}'.")

    # Sort larger spaces first so primary living spaces claim wider strip proportions.
    ordered = sorted(brief.rooms, key=lambda r: (-r.target_area, r.id))
    strip_count = min(len(ordered), _choose_strip_count(len(ordered)))
    strips = _partition_into_balanced_strips(ordered, strip_count)
    total_target = sum(r.target_area for r in ordered)

    placed: list[PlacedRoom] = []
    if chosen == "horizontal":
        cursor_y = min_y
        for s_idx, strip in enumerate(strips):
            strip_area = sum(r.target_area for r in strip)
            strip_h = (max_y - cursor_y) if s_idx == len(strips) - 1 else box_h * (strip_area / total_target)
            cursor_x = min_x
            for r_idx, room in enumerate(strip):
                room_w = (
                    (max_x - cursor_x)
                    if r_idx == len(strip) - 1
                    else box_w * (room.target_area / strip_area)
                )
                placed.append(
                    PlacedRoom(
                        spec=room,
                        rect=Rect(cursor_x, cursor_y, cursor_x + room_w, cursor_y + strip_h),
                    )
                )
                cursor_x += room_w
            cursor_y += strip_h
    else:
        cursor_x = min_x
        for s_idx, strip in enumerate(strips):
            strip_area = sum(r.target_area for r in strip)
            strip_w = (max_x - cursor_x) if s_idx == len(strips) - 1 else box_w * (strip_area / total_target)
            cursor_y = min_y
            for r_idx, room in enumerate(strip):
                room_h = (
                    (max_y - cursor_y)
                    if r_idx == len(strip) - 1
                    else box_h * (room.target_area / strip_area)
                )
                placed.append(
                    PlacedRoom(
                        spec=room,
                        rect=Rect(cursor_x, cursor_y, cursor_x + strip_w, cursor_y + room_h),
                    )
                )
                cursor_y += room_h
            cursor_x += strip_w

    return LayoutResult(
        orientation_used=chosen,
        strip_count=len(strips),
        placed_rooms=placed,
    )
