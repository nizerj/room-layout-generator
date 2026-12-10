from pathlib import Path
import pytest

from room_layout.brief import BriefValidationError, load_brief, parse_brief, polygon_area

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def test_load_all_fixture_briefs():
    files = sorted(p for p in FIXTURES.glob("*.json") if not p.name.startswith("user_"))
    assert len(files) == 5
    for f in files:
        brief = load_brief(f)
        assert brief.boundary_area > 0
        assert len(brief.rooms) >= 4
        assert abs(brief.boundary_area - brief.total_target_area) < 1e-6


def test_polygon_area_l_shape():
    poly = [(0, 0), (6, 0), (6, 3), (3, 3), (3, 6), (0, 6)]
    assert polygon_area(poly) == pytest.approx(27.0)


def test_rejects_unknown_adjacency_and_duplicate_room():
    with pytest.raises(BriefValidationError, match="Duplicate room id"):
        parse_brief(
            {
                "name": "Dup",
                "boundary": [[0, 0], [5, 0], [5, 5], [0, 5]],
                "rooms": [
                    {"id": "a", "targetArea": 10},
                    {"id": "a", "targetArea": 15},
                ],
            }
        )

    with pytest.raises(BriefValidationError, match="unknown room id"):
        parse_brief(
            {
                "name": "BadAdj",
                "boundary": [[0, 0], [5, 0], [5, 5], [0, 5]],
                "rooms": [{"id": "a", "targetArea": 25}],
                "adjacencies": [["a", "missing"]],
            }
        )
