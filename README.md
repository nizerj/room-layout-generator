# room-layout-generator

Architectural floor-plan synthesis tool that parses room program briefs, partitions outer boundaries into rooms, audits spatial constraints, and renders interactive SVG layouts in Chrome.

## Implemented (v0.3)

- **Design-Brief Parser & Validator** (`src/room_layout/brief.py`): Parses JSON briefs defining an outer boundary polygon, target room areas (`m²`), required adjacency pairs, exterior-window flags, and minimum room widths, and detects non-rectangular boundary polygons.
- **Horizontal/Vertical Strip-Slicing v0 & Squarified BSP Solvers** (`src/room_layout/partitioner.py`, `src/room_layout/bsp.py`): Partitions the boundary bounding box using either proportional strip-slicing (`horizontal`, `vertical`, or `auto`) or multi-start squarified BSP returning ranked top-4 layout candidates with doorway placement.
- **Constraint-Audit Scorer** (`src/room_layout/scorer.py`): Evaluates per-room area error (`%`), shared-wall adjacency satisfaction (checking minimum doorway overlap length), exterior-window perimeter contact, BFS circulation reachability, pairwise overlap, total boundary coverage, and explicit audit warnings when non-rectangular boundaries (such as L-shapes) fall back to bounding-box partitioning.
- **SVG Floor-Plan Renderer** (`src/room_layout/svg_render.py`): Generates valid XML architectural SVG drawings with room fills, doorway swing arcs, realized vs. target area annotations, shared adjacency links, exterior window glazing, dimension chains, and scale bars.
- **Local Chrome CAD Studio UI & Synthetic Briefs** (`src/room_layout/server.py`, `src/room_layout/web/index.html`, `fixtures/`): Zero-dependency `http.server` web app featuring a room-program editor, raw JSON editor, top-4 SVG candidate thumbnail strip (click to load into the main viewport), **Download SVG** and **Download JSON** (`brief` + `layout` + `audit`) export buttons, `POST /api/briefs` persistence to `fixtures/user_*.json`, and five built-in synthetic briefs (`compact_1br.json`, `corner_2br.json`, `family_3br.json`, `l_wing_loft.json`, `studio_loft.json`).
- **Test Suite** (`tests/`): Automated `pytest` coverage across brief parsing, partitioning and BSP geometry, constraint scoring, L-shape bounding-box fallback flagging, top-4 candidate ranking, SVG XML validity, and HTTP endpoints including `POST /api/briefs`.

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
