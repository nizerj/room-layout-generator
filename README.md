# room-layout-generator

Architectural floor-plan synthesis tool that parses room program briefs, partitions outer boundaries into rooms, audits spatial constraints, and renders interactive SVG layouts in Chrome.

## Implemented Baseline (v0.1)

- **Design-Brief Parser & Validator** (`src/room_layout/brief.py`): Parses JSON briefs defining an outer boundary polygon, target room areas (`m²`), required adjacency pairs, exterior-window flags, and minimum room widths.
- **Horizontal/Vertical Strip-Slicing v0 Partitioner** (`src/room_layout/partitioner.py`): Partitions the boundary bounding box into proportional strips and subdivides each strip by target room area (`horizontal`, `vertical`, or `auto` aspect-driven strip orientation).
- **Constraint-Audit Scorer** (`src/room_layout/scorer.py`): Evaluates per-room area error (`%`), shared-wall adjacency satisfaction (checking minimum doorway overlap length), exterior-window perimeter contact, pairwise overlap, and total boundary coverage.
- **SVG Floor-Plan Renderer** (`src/room_layout/svg_render.py`): Generates architectural SVG drawings with room fills, realized vs. target area annotations, shared adjacency links, exterior edge highlights, and scale bars.
- **Local Chrome UI & Synthetic Briefs** (`src/room_layout/server.py`, `fixtures/`): Zero-dependency `http.server` web app for loading fixtures, editing brief JSON, switching strip orientation, and inspecting constraint-audit diagnostics.
- **Test Suite** (`tests/`): Automated `pytest` coverage across brief parsing, partitioning geometry, constraint scoring, SVG generation, and HTTP endpoints.

## Running Locally

Start the local web server (default `http://127.0.0.1:8000`, override with `PORT`):

```bash
PYTHONPATH=src python3 -m room_layout.server
```

Run the test suite:

```bash
pytest
```

## Remaining Work (8+ Hour C2 Roadmap)

1. **Constrained Rectilinear Space-Planning Solver**: Replace greedy strip-slicing v0 with a branch-and-bound / simulated-annealing slicing-tree or MIP solver supporting non-rectangular rectilinear outer polygons (L/U/T-shapes) and automatic corridor/hallway synthesis.
2. **Hard Constraint Satisfaction**: Guarantee 100% adjacency graph reachability, required exterior-window edge contact, minimum aspect ratios, and door-clearance widths without manual tuning.
3. **Zero Overlap & Zero Waste Packing**: Enforce exact rectilinear tiling of the input boundary polygon with zero gaps and zero overlaps.
4. **Vector PDF Blueprint Export**: Generate multi-layer vector PDF outputs with architectural line weights, dimension chains, and constraint-audit summary tables.

### Done When Benchmarks

- Achieves 100% satisfaction of all required adjacency pairs and exterior-window flags across 500 synthetic design briefs (including L-shaped and courtyard outer polygons).
- Keeps realized room areas within 5% of target areas with zero room overlaps and zero wasted/uncovered area.
- Exports valid vector PDF floor plans passing `qpdf --check` across the benchmark suite.
