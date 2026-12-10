import json
import threading
import urllib.request
from pathlib import Path

from room_layout.brief import load_brief
from room_layout.partitioner import LayoutResult, PlacedRoom, Rect, partition_strip_v0
from room_layout.scorer import audit_layout, shared_boundary_length
from room_layout.server import create_server
from room_layout.svg_render import render_svg

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def test_shared_boundary_and_exterior_window_checks():
    brief = load_brief(FIXTURES / "studio_loft.json")
    # Hand-crafted exact layout satisfying all studio adjacencies and exterior windows
    specs = {r.id: r for r in brief.rooms}
    placed = [
        PlacedRoom(specs["studio"], Rect(0.0, 0.0, 5.0, 5.0)),      # 25 m², touches x=0, y=0
        PlacedRoom(specs["kitchen"], Rect(5.0, 0.0, 7.0, 4.0)),     # 8 m², touches x=7, y=0, shares 4m with studio
        PlacedRoom(specs["entry"], Rect(0.0, 5.0, 4.0, 6.0)),       # 4 m², shares 4m with studio
        PlacedRoom(specs["bath"], Rect(4.0, 5.0, 7.0, 6.0)),        # 3 m², shares 1m with entry
    ]
    layout = LayoutResult(orientation_used="manual", strip_count=2, placed_rooms=placed)
    audit = audit_layout(brief, layout)
    assert audit.adjacency_satisfied_count == audit.adjacency_total_count
    assert audit.exterior_satisfied_count == audit.exterior_required_count
    assert shared_boundary_length(placed[0].rect, placed[1].rect) == 4.0


def test_svg_renderer_and_http_endpoints():
    brief = load_brief(FIXTURES / "compact_1br.json")
    layout = partition_strip_v0(brief)
    audit = audit_layout(brief, layout)
    svg = render_svg(brief, layout, audit)
    assert svg.startswith("<svg ")
    assert "Living Room" in svg
    assert "</svg>" in svg

    server = create_server(port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/fixtures") as resp:
            data = json.loads(resp.read().decode("utf-8"))
        assert "compact_1br.json" in data["fixtures"]

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/fixtures/compact_1br.json") as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        assert payload["audit"]["coverageRatio"] == 1.0
        assert "<svg" in payload["svg"]

        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/generate",
            data=json.dumps({"brief": payload["brief"], "orientation": "vertical"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req) as resp:
            gen = json.loads(resp.read().decode("utf-8"))
        assert gen["orientation"] == "vertical"
    finally:
        server.shutdown()
        server.server_close()
