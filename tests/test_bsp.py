import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from room_layout.brief import load_brief, parse_brief
from room_layout.bsp import (
    BSPLeaf,
    BSPNode,
    aspect_ratio_penalty,
    generate_bsp_candidates,
    layout_aspect_penalty,
    materialize_bsp,
    place_doorways,
    rect_aspect_ratio,
    solve_bsp,
)
from room_layout.partitioner import LayoutResult, PlacedRoom, Rect
from room_layout.scorer import (
    Doorway,
    audit_layout,
    audit_reachability,
    is_valid_doorway,
    shared_wall_segment,
)
from room_layout.server import create_server, synthesize_payload

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def test_bsp_exact_coverage_zero_overlap_and_zero_area_error():
    for fixture_path in sorted(p for p in FIXTURES.glob("*.json") if not p.name.startswith("user_")):
        brief = load_brief(fixture_path)
        best = solve_bsp(brief, num_starts=24)

        assert best.rank == 1
        assert best.layout.orientation_used == "bsp"
        assert len(best.layout.placed_rooms) == len(brief.rooms)
        assert best.audit.total_overlap_area == pytest.approx(0.0, abs=1e-6)
        if brief.is_rectangular:
            assert best.audit.coverage_ratio == pytest.approx(1.0, abs=1e-6)
            assert best.audit.mean_area_error_pct == pytest.approx(0.0, abs=1e-4)
        else:
            assert best.audit.bounding_box_fallback is True
            assert best.audit.coverage_ratio == pytest.approx(
                brief.bounding_box_area / brief.boundary_area, abs=1e-6
            )
        assert best.audit.exterior_satisfied_count == best.audit.exterior_required_count
        assert best.audit.reachability is not None
        assert best.audit.reachability.all_reachable is True


def test_aspect_ratio_penalty_prefers_squarish_rooms():
    square = Rect(0.0, 0.0, 4.0, 4.0)
    balanced = Rect(0.0, 0.0, 4.0, 3.0)
    skinny = Rect(0.0, 0.0, 8.0, 1.0)

    assert rect_aspect_ratio(square) == pytest.approx(1.0)
    assert rect_aspect_ratio(skinny) == pytest.approx(8.0)

    p_square = aspect_ratio_penalty(square, min_width=2.0)
    p_balanced = aspect_ratio_penalty(balanced, min_width=2.0)
    p_skinny = aspect_ratio_penalty(skinny, min_width=2.0)

    assert p_square == pytest.approx(0.0)
    assert p_square < p_balanced < p_skinny

    brief = load_brief(FIXTURES / "studio_loft.json")
    specs = {r.id: r for r in brief.rooms}
    good_layout = LayoutResult(
        orientation_used="bsp",
        strip_count=0,
        placed_rooms=[
            PlacedRoom(specs["studio"], Rect(0.0, 0.0, 5.0, 5.0)),
            PlacedRoom(specs["kitchen"], Rect(5.0, 0.0, 7.0, 4.0)),
            PlacedRoom(specs["entry"], Rect(0.0, 5.0, 4.0, 6.0)),
            PlacedRoom(specs["bath"], Rect(4.0, 5.0, 7.0, 6.0)),
        ],
    )
    assert layout_aspect_penalty(good_layout) >= 0.0


def test_multi_start_bsp_ranking_and_deduplication():
    brief = load_brief(FIXTURES / "compact_1br.json")
    candidates = generate_bsp_candidates(brief, top_k=4, num_starts=24)

    assert 1 <= len(candidates) <= 4
    assert [c.rank for c in candidates] == list(range(1, len(candidates) + 1))

    # Scores must be strictly sorted descending.
    scores = [c.score for c in candidates]
    assert scores == sorted(scores, reverse=True)

    # Distinct geometry signatures across returned candidates.
    signatures = [
        tuple(
            (p.spec.id, round(p.rect.x0, 3), round(p.rect.y0, 3), round(p.rect.x1, 3), round(p.rect.y1, 3))
            for p in sorted(c.layout.placed_rooms, key=lambda r: r.spec.id)
        )
        for c in candidates
    ]
    assert len(set(signatures)) == len(signatures)

    with pytest.raises(ValueError, match="top_k"):
        generate_bsp_candidates(brief, top_k=0)
    with pytest.raises(ValueError, match="num_starts"):
        generate_bsp_candidates(brief, num_starts=0)


def test_bsp_single_room_edge_case():
    brief = parse_brief(
        {
            "name": "Single Room",
            "boundary": [[0, 0], [5, 0], [5, 4], [0, 4]],
            "rooms": [{"id": "main", "label": "Main", "type": "living", "targetArea": 20.0, "exteriorWindow": True}],
        }
    )
    candidates = generate_bsp_candidates(brief, top_k=3, num_starts=8)
    assert len(candidates) == 1
    cand = candidates[0]
    assert isinstance(cand.tree, BSPLeaf)
    assert cand.doorways == []
    assert cand.audit.reachability is not None
    assert cand.audit.reachability.all_reachable is True
    assert cand.audit.reachability.reachable_rooms == ["main"]


def test_materialize_bsp_tree_partitions_without_gaps():
    brief = load_brief(FIXTURES / "studio_loft.json")
    specs = {r.id: r for r in brief.rooms}
    tree = BSPNode(
        axis="vertical",
        ratio=25.0 / 42.0,
        first=BSPLeaf(specs["studio"]),
        second=BSPNode(
            axis="horizontal",
            ratio=8.0 / 17.0,
            first=BSPLeaf(specs["kitchen"]),
            second=BSPNode(
                axis="horizontal",
                ratio=4.0 / 9.0,
                first=BSPLeaf(specs["entry"]),
                second=BSPLeaf(specs["bath"]),
            ),
        ),
    )
    placed = materialize_bsp(tree, Rect(0.0, 0.0, 7.0, 6.0))
    layout = LayoutResult(orientation_used="bsp", strip_count=0, placed_rooms=placed)
    audit = audit_layout(brief, layout)
    assert audit.coverage_ratio == pytest.approx(1.0)
    assert audit.total_overlap_area == pytest.approx(0.0)
    assert audit.adjacency_satisfied_count == audit.adjacency_total_count
    assert audit.exterior_satisfied_count == audit.exterior_required_count


def test_doorway_placement_lies_on_shared_walls():
    brief = load_brief(FIXTURES / "studio_loft.json")
    best = solve_bsp(brief, num_starts=24)
    placed_map = best.layout.by_id()

    assert len(best.doorways) >= 1
    for door in best.doorways:
        assert is_valid_doorway(door, placed_map, brief.door_overlap_min)
        assert door.width + 1e-6 >= brief.door_overlap_min
        seg = shared_wall_segment(placed_map[door.room_a].rect, placed_map[door.room_b].rect)
        assert seg is not None
        axis, coord, s0, s1 = seg
        assert door.orientation == axis
        if axis == "vertical":
            assert door.x0 == pytest.approx(coord)
            assert door.x1 == pytest.approx(coord)
            assert min(door.y0, door.y1) >= s0 - 1e-6
            assert max(door.y0, door.y1) <= s1 + 1e-6
        else:
            assert door.y0 == pytest.approx(coord)
            assert door.y1 == pytest.approx(coord)
            assert min(door.x0, door.x1) >= s0 - 1e-6
            assert max(door.x0, door.x1) <= s1 + 1e-6


def test_doorway_fallback_vs_required_only():
    brief = parse_brief(
        {
            "name": "Partial Adjacency",
            "boundary": [[0, 0], [6, 0], [6, 4], [0, 4]],
            "doorOverlapMin": 0.85,
            "rooms": [
                {"id": "entry", "type": "hallway", "targetArea": 8.0},
                {"id": "living", "type": "living", "targetArea": 12.0},
                {"id": "closet", "type": "utility", "targetArea": 4.0},
            ],
            "adjacencies": [["entry", "living"]],
        }
    )
    specs = {r.id: r for r in brief.rooms}
    layout = LayoutResult(
        orientation_used="bsp",
        strip_count=0,
        placed_rooms=[
            PlacedRoom(specs["entry"], Rect(0.0, 0.0, 2.0, 4.0)),
            PlacedRoom(specs["living"], Rect(2.0, 0.0, 6.0, 3.0)),
            PlacedRoom(specs["closet"], Rect(2.0, 3.0, 6.0, 4.0)),
        ],
    )

    req_only = place_doorways(brief, layout, connect_unreachable=False)
    assert len(req_only) == 1
    assert req_only[0].required_adjacency is True
    reach_req_only = audit_reachability(brief, layout, doorways=req_only)
    assert reach_req_only.all_reachable is False
    assert reach_req_only.unreachable_rooms == ["closet"]

    with_fallback = place_doorways(brief, layout, connect_unreachable=True)
    assert len(with_fallback) == 2
    assert any(not d.required_adjacency for d in with_fallback)
    reach_full = audit_reachability(brief, layout, doorways=with_fallback)
    assert reach_full.all_reachable is True
    assert reach_full.unreachable_rooms == []


def test_bfs_reachability_rejects_invalid_and_narrow_doorways():
    brief = parse_brief(
        {
            "name": "Reachability Validation",
            "boundary": [[0, 0], [6, 0], [6, 4], [0, 4]],
            "doorOverlapMin": 0.85,
            "rooms": [
                {"id": "entry", "type": "hallway", "targetArea": 8.0},
                {"id": "living", "type": "living", "targetArea": 12.0},
                {"id": "closet", "type": "utility", "targetArea": 4.0},
            ],
        }
    )
    specs = {r.id: r for r in brief.rooms}
    layout = LayoutResult(
        orientation_used="bsp",
        strip_count=0,
        placed_rooms=[
            PlacedRoom(specs["entry"], Rect(0.0, 0.0, 2.0, 4.0)),
            PlacedRoom(specs["living"], Rect(2.0, 0.0, 6.0, 3.0)),
            PlacedRoom(specs["closet"], Rect(2.0, 3.0, 6.0, 4.0)),
        ],
    )

    valid_entry_living = Doorway("entry", "living", 2.0, 1.0, 2.0, 2.0, 1.0, "vertical")
    too_narrow = Doorway("living", "closet", 3.5, 3.0, 4.0, 3.0, 0.5, "horizontal")
    off_wall = Doorway("living", "closet", 3.5, 2.0, 4.5, 2.0, 1.0, "horizontal")

    bad_audit = audit_reachability(brief, layout, doorways=[valid_entry_living, too_narrow, off_wall])
    assert bad_audit.valid_doorway_count == 1
    assert bad_audit.invalid_doorway_count == 2
    assert bad_audit.all_reachable is False
    assert bad_audit.reachable_rooms == ["entry", "living"]
    assert bad_audit.unreachable_rooms == ["closet"]

    valid_living_closet = Doorway("living", "closet", 3.5, 3.0, 4.5, 3.0, 1.0, "horizontal")
    ok_audit = audit_reachability(brief, layout, doorways=[valid_entry_living, valid_living_closet])
    assert ok_audit.valid_doorway_count == 2
    assert ok_audit.invalid_doorway_count == 0
    assert ok_audit.all_reachable is True
    assert ok_audit.distances == {"entry": 0, "living": 1, "closet": 2}


def test_bfs_reachability_detects_geometrically_isolated_room():
    brief = parse_brief(
        {
            "name": "Narrow Sliver Isolation",
            "boundary": [[0, 0], [6, 0], [6, 4], [0, 4]],
            "doorOverlapMin": 0.85,
            "rooms": [
                {"id": "entry", "type": "hallway", "targetArea": 12.0, "minWidth": 0.4},
                {"id": "living", "type": "living", "targetArea": 10.5, "minWidth": 0.4},
                {"id": "storage", "type": "utility", "targetArea": 1.25, "minWidth": 0.4},
                {"id": "nook", "type": "utility", "targetArea": 0.25, "minWidth": 0.4},
            ],
        }
    )
    specs = {r.id: r for r in brief.rooms}
    layout = LayoutResult(
        orientation_used="manual",
        strip_count=2,
        placed_rooms=[
            PlacedRoom(specs["entry"], Rect(0.0, 0.0, 3.0, 4.0)),
            PlacedRoom(specs["living"], Rect(3.0, 0.0, 6.0, 3.5)),
            PlacedRoom(specs["storage"], Rect(3.0, 3.5, 5.5, 4.0)),
            PlacedRoom(specs["nook"], Rect(5.5, 3.5, 6.0, 4.0)),
        ],
    )
    reach = audit_reachability(brief, layout, doorways=None)
    assert reach.all_reachable is False
    assert reach.unreachable_rooms == ["nook"]


def test_server_bsp_solver_and_candidates_endpoints():
    brief_data = json.loads((FIXTURES / "compact_1br.json").read_text(encoding="utf-8"))

    strip_payload = synthesize_payload(brief_data, orientation="auto", solver="strip_v0", top_k=3)
    assert strip_payload["solver"] == "strip_v0"
    assert len(strip_payload["candidates"]) <= 3
    assert strip_payload["reachability"]["allReachable"] is True

    bsp_payload = synthesize_payload(brief_data, solver="bsp", top_k=3)
    assert bsp_payload["solver"] == "bsp"
    assert bsp_payload["orientation"] == "bsp"
    assert len(bsp_payload["doorways"]) >= 1
    assert bsp_payload["audit"]["reachability"]["allReachable"] is True

    server = create_server(port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/api/fixtures/compact_1br.json?solver=bsp&topK=3"
        ) as resp:
            fix = json.loads(resp.read().decode("utf-8"))
        assert fix["solver"] == "bsp"
        assert fix["audit"]["coverageRatio"] == 1.0
        assert fix["reachability"]["allReachable"] is True
        assert 1 <= len(fix["candidates"]) <= 3

        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/generate",
            data=json.dumps({"brief": brief_data, "solver": "bsp", "topK": 4}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req) as resp:
            gen = json.loads(resp.read().decode("utf-8"))
        assert gen["solver"] == "bsp"
        assert gen["orientation"] == "bsp"
        assert gen["reachability"]["allReachable"] is True
        assert 1 <= len(gen["candidates"]) <= 4
        assert "<svg" in gen["svg"]

        bad_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/generate",
            data=json.dumps({"brief": brief_data, "solver": "unknown"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(bad_req)
        assert exc_info.value.code == 422
    finally:
        server.shutdown()
        server.server_close()
