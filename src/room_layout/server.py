"""Local HTTP server and Chrome UI for room-layout-generator."""

from __future__ import annotations

import json
import os
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from .brief import BriefValidationError, parse_brief
from .partitioner import partition_strip_v0
from .scorer import audit_layout
from .svg_render import render_svg

PACKAGE_DIR = Path(__file__).resolve().parent
WEB_DIR = PACKAGE_DIR / "web"
ROOT_DIR = PACKAGE_DIR.parent.parent
FIXTURES_DIR = ROOT_DIR / "fixtures"


def list_fixtures() -> list[str]:
    if not FIXTURES_DIR.exists():
        return []
    return sorted(p.name for p in FIXTURES_DIR.iterdir() if p.is_file() and p.suffix == ".json")


def synthesize_payload(data: dict, orientation: str = "auto") -> dict:
    brief = parse_brief(data)
    layout = partition_strip_v0(brief, orientation=orientation)  # type: ignore[arg-type]
    audit = audit_layout(brief, layout)
    svg = render_svg(brief, layout, audit)
    return {
        "orientation": layout.orientation_used,
        "stripCount": layout.strip_count,
        "audit": audit.to_dict(),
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
            brief_data = json.loads(fpath.read_text(encoding="utf-8"))
            result = synthesize_payload(brief_data, orientation="auto")
            self._send_json(HTTPStatus.OK, {"brief": brief_data, **result})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path != "/api/generate":
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            return

        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8")
        try:
            body = json.loads(raw)
            brief_data = body.get("brief", body)
            orientation = body.get("orientation", "auto")
            result = synthesize_payload(brief_data, orientation=orientation)
            self._send_json(HTTPStatus.OK, result)
        except (json.JSONDecodeError, BriefValidationError, ValueError) as exc:
            self._send_json(HTTPStatus.UNPROCESSABLE_ENTITY, {"error": str(exc)})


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
