import json
import threading
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from room_layout.brief import load_brief, parse_brief
from room_layout.bsp import generate_bsp_candidates
from room_layout.partitioner import partition_strip_v0
from room_layout.scorer import audit_layout
from room_layout.server import create_server, synthesize_payload
from room_layout.svg_render import render_svg

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def test_new_briefs_parse_and_flag_l_shape_bounding_box():
    corner = load_brief(FIXTURES / "corner_2br.json")
    assert corner.is_rectangular is True
    assert corner.boundary_area == pytest.approx(80.0)
    assert len(corner.rooms) >= 6

    corner_layout = partition_strip_v0(corner)
    corner_audit = audit_layout(corner, corner_layout)
    assert corner_audit.non_rectangular_boundary is False
    assert corner_audit.bounding_box_fallback is False
    assert corner_audit.warnings == ()

    loft = load_brief(FIXTURES / "l_wing_loft.json")
    assert loft.is_rectangular is False
    assert loft.boundary_area == pytest.approx(76.5)
    assert loft.bounding_box_area == pytest.approx(99.0)
    assert len(loft.rooms) >= 5

    loft_layout = partition_strip_v0(loft)
    loft_audit = audit_layout(loft, loft_layout)
    assert loft_audit.non_rectangular_boundary is True
    assert loft_audit.bounding_box_fallback is True
    assert len(loft_audit.warnings) >= 1
    assert "bounding box" in loft_audit.warnings[0].lower()

    audit_dict = loft_audit.to_dict()
    assert audit_dict["nonRectangularBoundary"] is True
    assert audit_dict["boundingBoxFallback"] is True
    assert len(audit_dict["warnings"]) >= 1


def test_top4_endpoint_returns_at_most_4_ranked_candidates():
    for fixture_name in ("compact_1br.json", "corner_2br.json", "l_wing_loft.json"):
        brief_data = json.loads((FIXTURES / fixture_name).read_text(encoding="utf-8"))
        payload = synthesize_payload(brief_data, solver="bsp")
        cands = payload["candidates"]
        assert 1 <= len(cands) <= 4
        scores = [c["score"] for c in cands]
        assert scores == sorted(scores, reverse=True)
        assert [c["rank"] for c in cands] == list(range(1, len(cands) + 1))

    server = create_server(port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/api/fixtures/l_wing_loft.json?solver=bsp"
        ) as resp:
            assert resp.status == 200
            fix = json.loads(resp.read().decode("utf-8"))
        assert 1 <= len(fix["candidates"]) <= 4
        assert fix["audit"]["boundingBoxFallback"] is True
        assert len(fix["audit"]["warnings"]) >= 1

        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/generate",
            data=json.dumps({"brief": fix["brief"], "solver": "bsp"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            gen = json.loads(resp.read().decode("utf-8"))
        cands = gen["candidates"]
        assert 1 <= len(cands) <= 4
        assert [c["score"] for c in cands] == sorted((c["score"] for c in cands), reverse=True)
    finally:
        server.shutdown()
        server.server_close()


def test_svg_export_is_valid_xml():
    for path in sorted(FIXTURES.glob("*.json")):
        if path.name.startswith("user_"):
            continue
        brief = load_brief(path)
        candidates = generate_bsp_candidates(brief, top_k=4)
        for cand in candidates:
            svg = render_svg(brief, cand.layout, cand.audit, doorways=cand.doorways)
            root = ET.fromstring(svg)
            assert root.tag.endswith("svg")

    special_brief = parse_brief(
        {
            "name": "A & B <Loft> \"Test\"",
            "boundary": [[0, 0], [8, 0], [8, 6], [0, 6]],
            "rooms": [
                {"id": "r1", "label": "Living & Dining <Main>", "type": "living", "targetArea": 30.0, "exteriorWindow": True},
                {"id": "r2", "label": "Bath & Utility", "type": "bathroom", "targetArea": 18.0, "exteriorWindow": False},
            ],
            "adjacencies": [["r1", "r2"]],
        }
    )
    layout = partition_strip_v0(special_brief)
    audit = audit_layout(special_brief, layout)
    svg = render_svg(special_brief, layout, audit)
    root = ET.fromstring(svg)
    assert root.tag.endswith("svg")


def test_post_api_briefs_saves_user_fixture_and_validates():
    brief_data = json.loads((FIXTURES / "corner_2br.json").read_text(encoding="utf-8"))
    brief_data["name"] = "Edited Test Corner Plan"

    server = create_server(port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    saved_path: Path | None = None
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/briefs",
            data=json.dumps({"brief": brief_data}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            result = json.loads(resp.read().decode("utf-8"))

        filename = result["filename"]
        assert result["saved"] is True
        assert filename.startswith("user_")
        assert filename.endswith(".json")
        assert filename in result["fixtures"]

        saved_path = FIXTURES / filename
        assert saved_path.is_file()
        reloaded = load_brief(saved_path)
        assert reloaded.name == "Edited Test Corner Plan"

        bad_req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/briefs",
            data=json.dumps({"brief": {"name": "", "boundary": [], "rooms": []}}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(bad_req)
        assert exc_info.value.code == 422
    finally:
        server.shutdown()
        server.server_close()
        if saved_path is not None and saved_path.exists():
            saved_path.unlink()
