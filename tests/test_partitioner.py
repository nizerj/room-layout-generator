from pathlib import Path
import pytest

from room_layout.brief import load_brief
from room_layout.partitioner import partition_strip_v0
from room_layout.scorer import audit_layout

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


@pytest.mark.parametrize("orientation", ["auto", "horizontal", "vertical"])
def test_strip_partitioner_exact_coverage_zero_overlap(orientation):
    for fixture_path in sorted(p for p in FIXTURES.glob("*.json") if not p.name.startswith("user_")):
        brief = load_brief(fixture_path)
        layout = partition_strip_v0(brief, orientation=orientation)
        assert len(layout.placed_rooms) == len(brief.rooms)

        audit = audit_layout(brief, layout)
        assert audit.total_overlap_area == pytest.approx(0.0, abs=1e-6)
        if brief.is_rectangular:
            assert audit.coverage_ratio == pytest.approx(1.0, abs=1e-6)
            assert audit.mean_area_error_pct == pytest.approx(0.0, abs=1e-4)
        else:
            assert audit.bounding_box_fallback is True
            assert audit.coverage_ratio == pytest.approx(
                brief.bounding_box_area / brief.boundary_area, abs=1e-6
            )


def test_strip_partitioner_rejects_unknown_orientation():
    brief = load_brief(FIXTURES / "studio_loft.json")
    with pytest.raises(ValueError, match="Unsupported orientation"):
        partition_strip_v0(brief, orientation="diagonal")  # type: ignore[arg-type]
