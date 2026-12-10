"""Squarified recursive Binary Space Partitioning (BSP) room layout solver."""

from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass, replace
from typing import Literal

from .brief import DesignBrief, RoomSpec
from .partitioner import LayoutResult, PlacedRoom, Rect
from .scorer import (
    AuditReport,
    Doorway,
    EPS,
    audit_layout,
    exterior_contact_length,
    identify_entry_zones,
    shared_wall_segment,
)

SplitAxis = Literal["horizontal", "vertical"]


@dataclass(frozen=True)
class BSPLeaf:
    spec: RoomSpec


@dataclass(frozen=True)
class BSPNode:
    axis: SplitAxis
    ratio: float
    first: BSPNode | BSPLeaf
    second: BSPNode | BSPLeaf


@dataclass(frozen=True)
class BspCandidate:
    rank: int
    tree: BSPNode | BSPLeaf
    layout: LayoutResult
    doorways: list[Doorway]
    audit: AuditReport
    aspect_penalty: float
    mean_aspect_ratio: float
    max_aspect_ratio: float
    score: float

    def to_dict(self) -> dict:
        return {
            "rank": self.rank,
            "score": round(self.score, 2),
            "orientation": self.layout.orientation_used,
            "aspectPenalty": round(self.aspect_penalty, 4),
            "meanAspectRatio": round(self.mean_aspect_ratio, 3),
            "maxAspectRatio": round(self.max_aspect_ratio, 3),
            "audit": self.audit.to_dict(),
            "doorways": [d.to_dict() for d in self.doorways],
            "rooms": [
                {
                    "id": p.spec.id,
                    "label": p.spec.label,
                    "x0": round(p.rect.x0, 4),
                    "y0": round(p.rect.y0, 4),
                    "x1": round(p.rect.x1, 4),
                    "y1": round(p.rect.y1, 4),
                }
                for p in self.layout.placed_rooms
            ],
        }


def rect_aspect_ratio(rect: Rect, eps: float = EPS) -> float:
    """Return aspect ratio (>= 1.0) of an axis-aligned rectangle."""
    short = min(rect.width, rect.height)
    long = max(rect.width, rect.height)
    if short <= eps:
        return 1e6 if long > eps else 1.0
    return long / short


def aspect_ratio_penalty(
    rect: Rect,
    min_width: float | None = None,
    ideal_max_ratio: float = 2.0,
    eps: float = EPS,
) -> float:
    """Compute architectural aspect-ratio and minimum-width penalty for a room rectangle."""
    ratio = rect_aspect_ratio(rect, eps=eps)
    excess = max(0.0, ratio - 1.0)
    over_ideal = max(0.0, ratio - ideal_max_ratio)
    penalty = 0.5 * excess + over_ideal * over_ideal
    if min_width is not None and min_width > eps:
        short = min(rect.width, rect.height)
        if short + eps < min_width:
            penalty += 4.0 * ((min_width - short) / min_width)
    return penalty


def layout_aspect_stats(layout: LayoutResult) -> tuple[float, float, float]:
    """Return `(mean_aspect_penalty, mean_aspect_ratio, max_aspect_ratio)` for a layout."""
    if not layout.placed_rooms:
        return 0.0, 1.0, 1.0
    penalties = [aspect_ratio_penalty(p.rect, min_width=p.spec.min_width) for p in layout.placed_rooms]
    ratios = [rect_aspect_ratio(p.rect) for p in layout.placed_rooms]
    n = len(layout.placed_rooms)
    return sum(penalties) / n, sum(ratios) / n, max(ratios)


def layout_aspect_penalty(layout: LayoutResult) -> float:
    """Return mean aspect-ratio penalty across all placed rooms in a layout."""
    mean_penalty, _, _ = layout_aspect_stats(layout)
    return mean_penalty


def _split_rect(rect: Rect, axis: SplitAxis, ratio: float) -> tuple[Rect, Rect]:
    if axis == "vertical":
        split_x = rect.x0 + rect.width * ratio
        return Rect(rect.x0, rect.y0, split_x, rect.y1), Rect(split_x, rect.y0, rect.x1, rect.y1)
    split_y = rect.y0 + rect.height * ratio
    return Rect(rect.x0, rect.y0, rect.x1, split_y), Rect(rect.x0, split_y, rect.x1, rect.y1)


def materialize_bsp(node: BSPNode | BSPLeaf, rect: Rect) -> list[PlacedRoom]:
    """Recursively materialize a BSP tree into concrete PlacedRoom rectangles."""
    if isinstance(node, BSPLeaf):
        return [PlacedRoom(spec=node.spec, rect=rect)]
    r_first, r_second = _split_rect(rect, node.axis, node.ratio)
    return materialize_bsp(node.first, r_first) + materialize_bsp(node.second, r_second)


def place_doorways(
    brief: DesignBrief,
    layout: LayoutResult,
    door_width: float | None = None,
    connect_unreachable: bool = True,
) -> list[Doorway]:
    """
    Place architectural doorway connectors centered along valid shared walls.

    First places doorways for all satisfied required adjacencies in `brief.adjacencies`.
    If `connect_unreachable` is True, adds minimal circulation doorways along valid
    shared walls (preferring hallway/living connectors) so all reachable components
    connect to the entry/living zone.
    """
    placed_map = layout.by_id()
    spec_map = {r.id: r for r in brief.rooms}
    requested_w = door_width if door_width is not None else max(brief.door_overlap_min, 0.9)

    def _make_door(id_a: str, id_b: str, required: bool) -> tuple[Doorway, float] | None:
        if id_a not in placed_map or id_b not in placed_map:
            return None
        seg = shared_wall_segment(placed_map[id_a].rect, placed_map[id_b].rect, eps=EPS)
        if seg is None:
            return None
        axis, coord, seg_start, seg_end = seg
        seg_len = seg_end - seg_start
        if seg_len + EPS < brief.door_overlap_min:
            return None
        actual_w = min(max(requested_w, brief.door_overlap_min), seg_len)
        mid = 0.5 * (seg_start + seg_end)
        d0 = mid - 0.5 * actual_w
        d1 = mid + 0.5 * actual_w
        if axis == "vertical":
            x0, y0, x1, y1 = coord, d0, coord, d1
        else:
            x0, y0, x1, y1 = d0, coord, d1, coord
        door = Doorway(
            room_a=id_a,
            room_b=id_b,
            x0=x0,
            y0=y0,
            x1=x1,
            y1=y1,
            width=actual_w,
            orientation=axis,
            required_adjacency=required,
        )
        return door, seg_len

    doorways: list[Doorway] = []
    connected_pairs: set[tuple[str, str]] = set()
    adj_graph: dict[str, set[str]] = {r.id: set() for r in brief.rooms}

    for room_a, room_b in brief.adjacencies:
        key = (min(room_a, room_b), max(room_a, room_b))
        if key in connected_pairs:
            continue
        made = _make_door(room_a, room_b, required=True)
        if made is not None:
            door, _ = made
            doorways.append(door)
            connected_pairs.add(key)
            adj_graph[room_a].add(room_b)
            adj_graph[room_b].add(room_a)

    if not connect_unreachable or len(placed_map) <= 1:
        return doorways

    entry_zones = identify_entry_zones(brief)

    def _compute_reachable() -> set[str]:
        visited: set[str] = set()
        queue: deque[str] = deque()
        for root in entry_zones:
            if root in placed_map and root not in visited:
                visited.add(root)
                queue.append(root)
        while queue:
            cur = queue.popleft()
            for nxt in sorted(adj_graph.get(cur, ())):
                if nxt not in visited:
                    visited.add(nxt)
                    queue.append(nxt)
        return visited

    def _transit_priority(room_id: str) -> int:
        rtype = spec_map[room_id].room_type.lower()
        if rtype in {"hallway", "corridor", "entry", "foyer", "vestibule"}:
            return 0
        if rtype == "living":
            return 1
        if rtype == "bathroom":
            return 3
        return 2

    reachable = _compute_reachable()
    all_ids = [r.id for r in brief.rooms if r.id in placed_map]

    while len(reachable) < len(all_ids):
        best_choice: tuple[tuple[int, int, float, str, str], Doorway] | None = None
        for u in sorted(reachable):
            for v in all_ids:
                if v in reachable:
                    continue
                key = (min(u, v), max(u, v))
                if key in connected_pairs:
                    continue
                made = _make_door(u, v, required=False)
                if made is None:
                    continue
                door, seg_len = made
                rank_key = (_transit_priority(u), _transit_priority(v), -seg_len, u, v)
                if best_choice is None or rank_key < best_choice[0]:
                    best_choice = (rank_key, door)

        if best_choice is None:
            break

        _, chosen_door = best_choice
        doorways.append(chosen_door)
        key = (min(chosen_door.room_a, chosen_door.room_b), max(chosen_door.room_a, chosen_door.room_b))
        connected_pairs.add(key)
        adj_graph[chosen_door.room_a].add(chosen_door.room_b)
        adj_graph[chosen_door.room_b].add(chosen_door.room_a)
        reachable = _compute_reachable()

    return doorways


def _build_adjacency_map(brief: DesignBrief) -> dict[str, set[str]]:
    adj: dict[str, set[str]] = {r.id: set() for r in brief.rooms}
    for a, b in brief.adjacencies:
        adj[a].add(b)
        adj[b].add(a)
    return adj


def _score_bsp_split(
    rect_first: Rect,
    group_first: list[RoomSpec],
    rect_second: Rect,
    group_second: list[RoomSpec],
    ratio_first: float,
    axis: SplitAxis,
    pref_axis: SplitAxis,
    bbox: tuple[float, float, float, float],
    door_overlap_min: float,
    adj_map: dict[str, set[str]],
) -> float:
    cost = 0.0
    for child_rect, child_group in ((rect_first, group_first), (rect_second, group_second)):
        if len(child_group) == 1:
            cost += aspect_ratio_penalty(child_rect, min_width=child_group[0].min_width)
        else:
            r_ratio = rect_aspect_ratio(child_rect)
            cost += 0.35 * max(0.0, r_ratio - 1.0) + max(0.0, r_ratio - 2.5) ** 2
            max_min_w = max(r.min_width for r in child_group)
            if min(child_rect.width, child_rect.height) + EPS < max_min_w:
                cost += 1.5
        if any(r.exterior_window for r in child_group):
            if exterior_contact_length(child_rect, bbox) + EPS < door_overlap_min:
                cost += 12.0

    if axis != pref_axis:
        cost += 0.25

    cost += 0.35 * abs(ratio_first - 0.5)

    cross_adj = sum(
        1 for r1 in group_first for r2 in group_second if r2.id in adj_map.get(r1.id, ())
    )
    if len(group_first) == 1 or len(group_second) == 1:
        cost -= 0.35 * cross_adj
    else:
        cost += 0.20 * cross_adj

    return cost


def _build_bsp(
    rooms: list[RoomSpec],
    rect: Rect,
    bbox: tuple[float, float, float, float],
    door_overlap_min: float,
    adj_map: dict[str, set[str]],
    rng: random.Random | None = None,
    noise: float = 0.0,
) -> BSPNode | BSPLeaf:
    if len(rooms) == 1:
        return BSPLeaf(spec=rooms[0])

    total_area = sum(r.target_area for r in rooms)
    pref_axis: SplitAxis = "vertical" if rect.width >= rect.height else "horizontal"
    alt_axis: SplitAxis = "horizontal" if pref_axis == "vertical" else "vertical"

    best_cost = float("inf")
    best_choice: tuple[SplitAxis, float, list[RoomSpec], list[RoomSpec], Rect, Rect] | None = None

    for k in range(1, len(rooms)):
        group_a = rooms[:k]
        group_b = rooms[k:]
        ratio_a = sum(r.target_area for r in group_a) / total_area
        for axis in (pref_axis, alt_axis):
            for flip in (False, True):
                first_group, second_group = (group_b, group_a) if flip else (group_a, group_b)
                first_ratio = (1.0 - ratio_a) if flip else ratio_a
                r_first, r_second = _split_rect(rect, axis, first_ratio)
                split_cost = _score_bsp_split(
                    rect_first=r_first,
                    group_first=first_group,
                    rect_second=r_second,
                    group_second=second_group,
                    ratio_first=first_ratio,
                    axis=axis,
                    pref_axis=pref_axis,
                    bbox=bbox,
                    door_overlap_min=door_overlap_min,
                    adj_map=adj_map,
                )
                if noise > 0.0 and rng is not None:
                    split_cost += rng.uniform(0.0, noise)
                if split_cost < best_cost:
                    best_cost = split_cost
                    best_choice = (axis, first_ratio, first_group, second_group, r_first, r_second)

    assert best_choice is not None
    axis, first_ratio, first_group, second_group, r_first, r_second = best_choice
    return BSPNode(
        axis=axis,
        ratio=first_ratio,
        first=_build_bsp(first_group, r_first, bbox, door_overlap_min, adj_map, rng=rng, noise=noise),
        second=_build_bsp(second_group, r_second, bbox, door_overlap_min, adj_map, rng=rng, noise=noise),
    )


def _build_chain_bsp(rooms: list[RoomSpec], axis: SplitAxis) -> BSPNode | BSPLeaf:
    if len(rooms) == 1:
        return BSPLeaf(spec=rooms[0])
    total = sum(r.target_area for r in rooms)
    mid = max(1, len(rooms) // 2)
    left = rooms[:mid]
    right = rooms[mid:]
    ratio = sum(r.target_area for r in left) / total
    return BSPNode(
        axis=axis,
        ratio=ratio,
        first=_build_chain_bsp(left, axis),
        second=_build_chain_bsp(right, axis),
    )


def _worst_strip_aspect(row: list[RoomSpec], short_side: float, total_area: float, rect_area: float) -> float:
    if not row or short_side <= EPS or total_area <= EPS:
        return float("inf")
    row_area = rect_area * (sum(r.target_area for r in row) / total_area)
    strip_thickness = row_area / short_side
    if strip_thickness <= EPS:
        return float("inf")
    worst = 0.0
    row_sum = sum(r.target_area for r in row)
    for r in row:
        room_span = short_side * (r.target_area / row_sum)
        if room_span <= EPS:
            return float("inf")
        worst = max(worst, max(strip_thickness / room_span, room_span / strip_thickness))
    return worst


def _build_squarified_treemap_bsp(rooms: list[RoomSpec], rect: Rect) -> BSPNode | BSPLeaf:
    """Squarified treemap BSP peeling rows along the shorter edge to minimize worst aspect ratio."""
    if len(rooms) == 1:
        return BSPLeaf(spec=rooms[0])

    total_area = sum(r.target_area for r in rooms)
    rect_area = rect.area
    cut_axis: SplitAxis = "vertical" if rect.width >= rect.height else "horizontal"
    strip_axis: SplitAxis = "horizontal" if cut_axis == "vertical" else "vertical"
    short_side = min(rect.width, rect.height)

    row: list[RoomSpec] = [rooms[0]]
    best_worst = _worst_strip_aspect(row, short_side, total_area, rect_area)

    idx = 1
    while idx < len(rooms):
        candidate_row = row + [rooms[idx]]
        candidate_worst = _worst_strip_aspect(candidate_row, short_side, total_area, rect_area)
        if candidate_worst <= best_worst + EPS:
            row = candidate_row
            best_worst = candidate_worst
            idx += 1
        else:
            break

    if idx >= len(rooms):
        return _build_chain_bsp(row, strip_axis)

    rest = rooms[idx:]
    ratio = sum(r.target_area for r in row) / total_area
    r_first, r_second = _split_rect(rect, cut_axis, ratio)
    return BSPNode(
        axis=cut_axis,
        ratio=ratio,
        first=_build_chain_bsp(row, strip_axis),
        second=_build_squarified_treemap_bsp(rest, r_second),
    )


def _collect_internal_paths(node: BSPNode | BSPLeaf, prefix: tuple[int, ...] = ()) -> list[tuple[int, ...]]:
    if isinstance(node, BSPLeaf):
        return []
    return [
        prefix,
        *_collect_internal_paths(node.first, prefix + (0,)),
        *_collect_internal_paths(node.second, prefix + (1,)),
    ]


def _mutate_node(
    node: BSPNode | BSPLeaf,
    path: tuple[int, ...],
    op: Literal["flip", "toggle_axis"],
) -> BSPNode | BSPLeaf:
    if isinstance(node, BSPLeaf):
        return node
    if not path:
        if op == "flip":
            return BSPNode(
                axis=node.axis,
                ratio=1.0 - node.ratio,
                first=node.second,
                second=node.first,
            )
        next_axis: SplitAxis = "horizontal" if node.axis == "vertical" else "vertical"
        return replace(node, axis=next_axis)
    if path[0] == 0:
        return replace(node, first=_mutate_node(node.first, path[1:], op))
    return replace(node, second=_mutate_node(node.second, path[1:], op))


def _compute_candidate_score(
    brief: DesignBrief,
    audit: AuditReport,
    aspect_penalty: float,
) -> float:
    area_score = max(0.0, 1.0 - audit.mean_area_error_pct / 25.0)
    adj_score = (
        (audit.adjacency_satisfied_count / audit.adjacency_total_count)
        if audit.adjacency_total_count
        else 1.0
    )
    ext_score = (
        (audit.exterior_satisfied_count / audit.exterior_required_count)
        if audit.exterior_required_count
        else 1.0
    )
    aspect_score = 1.0 / (1.0 + aspect_penalty)
    min_width_score = (
        sum(1 for r in audit.room_audits if r.min_width_ok) / len(audit.room_audits)
        if audit.room_audits
        else 1.0
    )
    reach_score = (
        len(audit.reachability.reachable_rooms) / len(brief.rooms)
        if audit.reachability is not None and brief.rooms
        else 1.0
    )
    overlap_penalty = min(1.0, audit.total_overlap_area / max(brief.boundary_area, 1.0))

    return max(
        0.0,
        (
            0.30 * adj_score
            + 0.22 * ext_score
            + 0.20 * area_score
            + 0.16 * aspect_score
            + 0.06 * min_width_score
            + 0.06 * reach_score
            - overlap_penalty
        )
        * 100.0,
    )


def _layout_signature(layout: LayoutResult) -> tuple:
    return tuple(
        (
            p.spec.id,
            round(p.rect.x0, 3),
            round(p.rect.y0, 3),
            round(p.rect.x1, 3),
            round(p.rect.y1, 3),
        )
        for p in sorted(layout.placed_rooms, key=lambda p: p.spec.id)
    )


def _evaluate_tree(brief: DesignBrief, tree: BSPNode | BSPLeaf, root_rect: Rect) -> BspCandidate:
    placed = materialize_bsp(tree, root_rect)
    layout = LayoutResult(orientation_used="bsp", strip_count=0, placed_rooms=placed)
    doorways = place_doorways(brief, layout, connect_unreachable=True)
    audit = audit_layout(brief, layout, doorways=doorways)
    aspect_pen, mean_ratio, max_ratio = layout_aspect_stats(layout)
    score = _compute_candidate_score(brief, audit, aspect_pen)
    return BspCandidate(
        rank=0,
        tree=tree,
        layout=layout,
        doorways=doorways,
        audit=audit,
        aspect_penalty=aspect_pen,
        mean_aspect_ratio=mean_ratio,
        max_aspect_ratio=max_ratio,
        score=score,
    )


def _refine_candidate(
    brief: DesignBrief,
    candidate: BspCandidate,
    root_rect: Rect,
    max_passes: int = 2,
) -> list[BspCandidate]:
    """Run greedy single-node flip/axis hill-climbing on a BSP tree and return all visited candidates."""
    current = candidate
    discovered: list[BspCandidate] = [current]
    for _ in range(max_passes):
        improved = False
        for path in _collect_internal_paths(current.tree):
            for op in ("flip", "toggle_axis"):
                mutated = _mutate_node(current.tree, path, op)  # type: ignore[arg-type]
                cand = _evaluate_tree(brief, mutated, root_rect)
                discovered.append(cand)
                if cand.score > current.score + 1e-6:
                    current = cand
                    improved = True
        if not improved:
            break
    return discovered


def _generate_orderings(
    brief: DesignBrief,
    adj_map: dict[str, set[str]],
    num_starts: int,
    seed: int,
) -> list[list[RoomSpec]]:
    rooms = list(brief.rooms)
    orderings: list[list[RoomSpec]] = [
        sorted(rooms, key=lambda r: (-r.target_area, r.id)),
        sorted(rooms, key=lambda r: (r.target_area, r.id)),
        sorted(rooms, key=lambda r: (not r.exterior_window, -r.target_area, r.id)),
        sorted(rooms, key=lambda r: (r.exterior_window, -r.target_area, r.id)),
    ]

    entry_ids = set(identify_entry_zones(brief))
    seed_rooms = sorted(
        rooms,
        key=lambda r: (r.id not in entry_ids, -len(adj_map.get(r.id, ())), -r.target_area, r.id),
    )
    for start_room in seed_rooms:
        ordered = [start_room]
        used = {start_room.id}
        while len(ordered) < len(rooms):
            candidates = [r for r in rooms if r.id not in used]
            last_id = ordered[-1].id
            nxt = max(
                candidates,
                key=lambda r: (
                    1 if r.id in adj_map.get(last_id, ()) else 0,
                    sum(1 for prev in ordered if r.id in adj_map.get(prev.id, ())),
                    r.target_area,
                    r.id,
                ),
            )
            ordered.append(nxt)
            used.add(nxt.id)
        orderings.append(ordered)

    rng = random.Random(seed)
    base_pool = list(orderings)
    while len(orderings) < num_starts:
        shuffled = list(rooms)
        rng.shuffle(shuffled)
        orderings.append(shuffled)
        if len(orderings) < num_starts and base_pool:
            orderings.append(list(base_pool[len(orderings) % len(base_pool)]))

    return orderings[:num_starts]


def generate_bsp_candidates(
    brief: DesignBrief,
    top_k: int = 5,
    num_starts: int = 32,
    seed: int = 42,
) -> list[BspCandidate]:
    """
    Generate and rank top-K squarified BSP layout candidates using multi-start search.

    Candidates are deduplicated by placed room geometry and ranked by:
    area accuracy, adjacency satisfaction, exterior-window contact, and aspect ratio.
    """
    if top_k <= 0:
        raise ValueError("top_k must be positive.")
    if num_starts <= 0:
        raise ValueError("num_starts must be positive.")

    min_x, min_y, max_x, max_y = brief.bounding_box
    root_rect = Rect(min_x, min_y, max_x, max_y)
    bbox = brief.bounding_box
    adj_map = _build_adjacency_map(brief)
    orderings = _generate_orderings(brief, adj_map, num_starts=num_starts, seed=seed)

    rng = random.Random(seed)
    deterministic_cutoff = min(len(orderings), len(brief.rooms) + 4)
    by_signature: dict[tuple, BspCandidate] = {}

    def _register(cand: BspCandidate) -> None:
        sig = _layout_signature(cand.layout)
        existing = by_signature.get(sig)
        if existing is None or cand.score > existing.score:
            by_signature[sig] = cand

    for idx, ordering in enumerate(orderings):
        noise = 0.0 if idx < deterministic_cutoff else 0.35
        tree = _build_bsp(
            rooms=ordering,
            rect=root_rect,
            bbox=bbox,
            door_overlap_min=brief.door_overlap_min,
            adj_map=adj_map,
            rng=rng,
            noise=noise,
        )
        _register(_evaluate_tree(brief, tree, root_rect))

        if idx < min(6, num_starts):
            sq_tree = _build_squarified_treemap_bsp(ordering, root_rect)
            _register(_evaluate_tree(brief, sq_tree, root_rect))

    # Refine the top few distinct candidates via local BSP flip/axis hill-climbing.
    seed_pool = sorted(
        by_signature.values(),
        key=lambda c: (-c.score, c.aspect_penalty),
    )[: min(4, len(by_signature))]
    for cand in seed_pool:
        for refined in _refine_candidate(brief, cand, root_rect, max_passes=2):
            _register(refined)

    ranked = sorted(
        by_signature.values(),
        key=lambda c: (
            -c.score,
            c.audit.mean_area_error_pct,
            -c.audit.adjacency_satisfied_count,
            -c.audit.exterior_satisfied_count,
            c.aspect_penalty,
        ),
    )[:top_k]

    return [replace(cand, rank=i + 1) for i, cand in enumerate(ranked)]


def solve_bsp(
    brief: DesignBrief,
    num_starts: int = 32,
    seed: int = 42,
) -> BspCandidate:
    """Return the highest-ranked BSP layout candidate for `brief`."""
    return generate_bsp_candidates(brief, top_k=1, num_starts=num_starts, seed=seed)[0]
