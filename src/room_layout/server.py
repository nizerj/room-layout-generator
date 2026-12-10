"""Local HTTP server and Chrome UI for room-layout-generator."""

from __future__ import annotations

import json
import os
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from .brief import BriefValidationError, parse_brief
from .bsp import generate_bsp_candidates, place_doorways
from .partitioner import partition_strip_v0
from .scorer import audit_layout
from .svg_render import render_svg

PACKAGE_DIR = Path(__file__).resolve().parent
WEB_DIR = PACKAGE_DIR / "web"
ROOT_DIR = PACKAGE_DIR.parent.parent
FIXTURES_DIR = ROOT_DIR / "fixtures"

DEFAULT_TOP_K = 4


def list_fixtures() -> list[str]:
    if not FIXTURES_DIR.exists():
        return []
    return sorted(p.name for p in FIXTURES_DIR.iterdir() if p.is_file() and p.suffix == ".json")


def _sanitize_user_brief_filename(raw_name: str) -> str:
    stem = Path(raw_name).name
    if stem.lower().endswith(".json"):
        stem = stem[:-5]
    if stem.lower().startswith("user_"):
        stem = stem[5:]
    slug = re.sub(r"[^a-z0-9]+", "_", stem.lower()).strip("_")
    slug = slug[:48].strip("_") or "brief"
    return f"user_{slug}.json"


def save_user_brief(brief_data: dict, filename: str | None = None) -> tuple[str, Path]:
    brief = parse_brief(brief_data)
    target_name = _sanitize_user_brief_filename(filename or brief.name)
    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
    target_path = FIXTURES_DIR / target_name
    target_path.write_text(json.dumps(brief_data, indent=2) + "\n", encoding="utf-8")
    return target_name, target_path


def synthesize_payload(
    data: dict,
    orientation: str = "auto",
    solver: str = "strip_v0",
    top_k: int = DEFAULT_TOP_K,
    num_starts: int = 32,
) -> dict:
    if solver not in {"strip_v0", "strip", "bsp"}:
        raise ValueError(f"Unsupported solver '{solver}'.")
    if top_k <= 0:
        raise ValueError("topK must be positive.")
    if num_starts <= 0:
        raise ValueError("numStarts must be positive.")

    brief = parse_brief(data)
    bsp_candidates = generate_bsp_candidates(brief, top_k=top_k, num_starts=num_starts)
    serialized_candidates = [
        {
            **cand.to_dict(),
            "svg": render_svg(brief, cand.layout, cand.audit, doorways=cand.doorways),
        }
        for cand in bsp_candidates
    ]

    if solver == "bsp":
        best = bsp_candidates[0]
        layout = best.layout
        doorways = best.doorways
        audit = best.audit
        svg = serialized_candidates[0]["svg"]
        solver_used = "bsp"
    else:
        layout = partition_strip_v0(brief, orientation=orientation)  # type: ignore[arg-type]
        doorways = place_doorways(brief, layout, connect_unreachable=True)
        audit = audit_layout(brief, layout, doorways=doorways)
        svg = render_svg(brief, layout, audit, doorways=doorways)
        solver_used = "strip_v0"

    return {
        "solver": solver_used,
        "orientation": layout.orientation_used,
        "stripCount": layout.strip_count,
        "audit": audit.to_dict(),
        "reachability": audit.reachability.to_dict() if audit.reachability else None,
        "doorways": [d.to_dict() for d in doorways],
        "svg": svg,
        "rooms": [
            {
                "id": p.spec.id,
                "label": p.spec.label,
                "x0": round(p.rect.x0, 4),
                "y0": round(p.rect.y0, 4),
                "x1": round(p.rect.x1, 4),
                "y1": round(p.rect.y1, 4),
            }
            for p in layout.placed_rooms
        ],
        "candidates": serialized_candidates,
    }


class RoomLayoutHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_text(self, status: int, content_type: str, text: str) -> None:
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8")
        body = json.loads(raw)
        if not isinstance(body, dict):
            raise BriefValidationError("Request body must be a JSON object.")
        return body

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/":
            html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
            self._send_text(HTTPStatus.OK, "text/html; charset=utf-8", html)
            return

        if parsed.path == "/api/fixtures":
            self._send_json(HTTPStatus.OK, {"fixtures": list_fixtures()})
            return

        if parsed.path.startswith("/api/fixtures/"):
            name = Path(unquote(parsed.path[len("/api/fixtures/") :])).name
            fpath = FIXTURES_DIR / name
            if not fpath.is_file() or fpath.suffix != ".json":
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Fixture '{name}' not found."})
                return
            query = parse_qs(parsed.query)
            try:
                solver = query.get("solver", ["strip_v0"])[0]
                orientation = query.get("orientation", ["auto"])[0]
                top_k = int(query.get("topK", [str(DEFAULT_TOP_K)])[0])
                brief_data = json.loads(fpath.read_text(encoding="utf-8"))
                result = synthesize_payload(
                    brief_data,
                    orientation=orientation,
                    solver=solver,
                    top_k=top_k,
                )
            except (ValueError, BriefValidationError) as exc:
                self._send_json(HTTPStatus.UNPROCESSABLE_ENTITY, {"error": str(exc)})
                return
            self._send_json(HTTPStatus.OK, {"brief": brief_data, **result})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/api/generate":
            try:
                body = self._read_json_body()
                brief_data = body.get("brief", body)
                orientation = body.get("orientation", "auto")
                solver = body.get("solver", "strip_v0")
                top_k = int(body.get("topK", DEFAULT_TOP_K))
                num_starts = int(body.get("numStarts", 32))
                result = synthesize_payload(
                    brief_data,
                    orientation=orientation,
                    solver=solver,
                    top_k=top_k,
                    num_starts=num_starts,
                )
                self._send_json(HTTPStatus.OK, result)
            except (json.JSONDecodeError, BriefValidationError, ValueError, TypeError) as exc:
                self._send_json(HTTPStatus.UNPROCESSABLE_ENTITY, {"error": str(exc)})
            return

        if parsed.path == "/api/briefs":
            try:
                body = self._read_json_body()
                brief_data = body.get("brief", body)
                raw_filename = body.get("filename") if "brief" in body else None
                if raw_filename is not None and not isinstance(raw_filename, str):
                    raise BriefValidationError("'filename' must be a string when provided.")
                saved_name, _ = save_user_brief(brief_data, filename=raw_filename)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "saved": True,
                        "filename": saved_name,
                        "fixtures": list_fixtures(),
                    },
                )
            except (json.JSONDecodeError, BriefValidationError, ValueError, TypeError) as exc:
                self._send_json(HTTPStatus.UNPROCESSABLE_ENTITY, {"error": str(exc)})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})


def create_server(host: str = "127.0.0.1", port: int = 8000) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), RoomLayoutHandler)


def main() -> None:
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    server = create_server(host=host, port=port)
    print(f"room-layout-generator listening on http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()


if __name__ == "__main__":
    main()
