import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

STATE = {"mode": "ok", "requests": []}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/health":
            self._json(200, {"status": "ok", "mode": STATE["mode"]})
            return
        if parsed.path == "/last":
            self._json(200, STATE["requests"][-1] if STATE["requests"] else {})
            return
        if parsed.path == "/mode":
            mode = parse_qs(parsed.query).get("value", ["ok"])[0]
            STATE["mode"] = mode
            self._json(200, {"mode": STATE["mode"]})
            return
        self._json(404, {"detail": "not found"})

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length).decode("utf-8", errors="replace")
        STATE["requests"].append(
            {
                "path": self.path,
                "headers": {key: value for key, value in self.headers.items()},
                "body": body,
            }
        )
        if STATE["mode"] == "fail":
            self._json(500, {"detail": "forced failure"})
            return
        if STATE["mode"] == "slow":
            import time

            time.sleep(8)
        self._json(200, {"received": True})

    def log_message(self, format: str, *args) -> None:
        return

    def _json(self, status: int, payload: dict) -> None:
        encoded = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8089), Handler).serve_forever()
