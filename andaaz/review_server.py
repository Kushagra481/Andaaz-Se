"""Local review server: python -m andaaz review out/<video_id> [--video dadi.mp4]

Binds to 127.0.0.1 only. No token locally: whoever can reach localhost already has the files.
"""

from __future__ import annotations

import json
import mimetypes
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .review import PAGE_CSP, LocalStore, ReviewError, apply_decisions, build_view, ui_html

MAX_BODY = 64 * 1024


def make_handler(store: LocalStore):
    class Handler(BaseHTTPRequestHandler):
        server_version = "AndaazReview/1"

        def log_message(self, fmt, *args):  # quiet
            pass

        def _send(self, status: int, body: bytes, ctype: str, extra: dict | None = None):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", PAGE_CSP)
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, status: int, data):
            self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def _video_id(self, query) -> str:
            vid = (query.get("video") or [store.video_id])[0]
            if vid != store.video_id:
                raise ReviewError(404, "This review was not found.")
            return vid

        def do_GET(self):
            url = urlparse(self.path)
            try:
                if url.path in ("/", "/index.html"):
                    return self._send(200, ui_html().encode("utf-8"), "text/html; charset=utf-8")
                if url.path == "/api/review":
                    return self._json(200, build_view(store, self._video_id(parse_qs(url.query))))
                if url.path.startswith("/files/frames/"):
                    name = url.path.rsplit("/", 1)[-1]
                    if not re.fullmatch(r"cue\d{3}_\d+\.jpg", name):
                        raise ReviewError(404, "Not found.")
                    path = store.dir / "frames" / name
                    if not path.exists():
                        raise ReviewError(404, "Not found.")
                    return self._send(200, path.read_bytes(), "image/jpeg")
                if url.path == "/files/video" and store.video_path:
                    return self._send_video(store.video_path)
                raise ReviewError(404, "Not found.")
            except ReviewError as exc:
                self._json(exc.status, {"error": exc.message})

        do_HEAD = do_GET

        def do_POST(self):
            url = urlparse(self.path)
            try:
                if url.path != "/api/review":
                    raise ReviewError(404, "Not found.")
                length = int(self.headers.get("Content-Length") or 0)
                if length <= 0 or length > MAX_BODY:
                    raise ReviewError(400, "Request body missing or too large.")
                try:
                    payload = json.loads(self.rfile.read(length))
                except json.JSONDecodeError as exc:
                    raise ReviewError(400, "Request body is not JSON.") from exc
                self._json(200, apply_decisions(store, self._video_id(parse_qs(url.query)), payload))
            except ReviewError as exc:
                self._json(exc.status, {"error": exc.message})

        def _send_video(self, path: Path):
            """Byte-range support so the <video> element can seek to a timestamp."""
            size = path.stat().st_size
            ctype = mimetypes.guess_type(path.name)[0] or "video/mp4"
            rng = self.headers.get("Range")
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", rng or "")
            if not m or (not m.group(1) and not m.group(2)):
                with path.open("rb") as f:
                    return self._send(200, f.read(), ctype, {"Accept-Ranges": "bytes"})
            if m.group(1):
                start = int(m.group(1))
                end = min(int(m.group(2)) if m.group(2) else size - 1, size - 1)
            else:  # suffix range: last N bytes
                start, end = max(0, size - int(m.group(2))), size - 1
            if start >= size or start > end:
                return self._send(416, b"", ctype, {"Content-Range": f"bytes */{size}"})
            end = min(end, start + 4 * 1024 * 1024 - 1)  # 4 MB chunks
            with path.open("rb") as f:
                f.seek(start)
                data = f.read(end - start + 1)
            self._send(206, data, ctype, {"Accept-Ranges": "bytes", "Content-Range": f"bytes {start}-{end}/{size}"})

    return Handler


def serve(out_dir: str | Path, video: str | Path | None = None, port: int = 8765, open_browser: bool = True):
    store = LocalStore(out_dir, video)
    build_view(store, store.video_id)  # fail fast if the pipeline has not run
    httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(store))
    url = f"http://127.0.0.1:{httpd.server_port}/#v={store.video_id}"
    print(f"Review page: {url}  (Ctrl+C to stop)")
    if open_browser:
        import webbrowser

        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return httpd
