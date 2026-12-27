"""A small HTTP server on 127.0.0.1 that answers like Ollama."""

import json
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Self


def answer(content: str, done_reason: str = "stop") -> tuple[int, Any]:
    message = {"role": "assistant", "content": content}
    return 200, {"message": message, "done": True, "done_reason": done_reason}


class FakeOllama:
    """``replies`` are served to /api/chat in order. "drop" closes the connection.

    With ``brain`` set, it makes each reply from the request instead.
    """

    def __init__(self) -> None:
        self.version = "0.34.1"
        self.capabilities = {
            "qwen3-vl:8b-instruct": ["completion", "vision"],
            "gemma4:e2b": ["completion", "vision", "thinking"],
            "nuqta-ocr:latest": ["completion", "vision"],
        }
        self.tag_extra: dict[str, dict[str, Any]] = {}
        self.replies: list[Any] = []
        self.brain: Callable[[dict[str, Any]], Any] | None = None
        self.chats: list[dict[str, Any]] = []
        self.paths: list[str] = []
        self.delay = threading.Event()

    def respond(self, path: str, body: dict[str, Any]) -> Any:
        self.paths.append(path)
        if path == "/api/version":
            return 200, {"version": self.version}
        if path == "/api/tags":
            return 200, {
                "models": [
                    {"name": n, "digest": f"digest-{n}", **self.tag_extra.get(n, {})}
                    for n in self.capabilities
                ]
            }
        if path == "/api/show":
            name = body["model"]
            return 200, {
                "capabilities": self.capabilities[name if ":" in name else f"{name}:latest"]
            }
        self.chats.append(body)
        if self.brain is not None:
            return self.brain(body)
        return self.replies.pop(0)

    def __enter__(self) -> Self:
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def _serve(self) -> None:
                size = int(self.headers.get("Content-Length") or 0)
                reply = fake.respond(self.path, json.loads(self.rfile.read(size) or b"{}"))
                if reply == "drop":
                    self.close_connection = True
                    return
                if reply == "hang":
                    fake.delay.wait(5)
                    return
                status, data = reply
                raw = (data if isinstance(data, str) else json.dumps(data)).encode()
                self.send_response(status)
                if status == 302:
                    self.send_header("Location", "/api/version")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            do_GET = do_POST = _serve

            def log_message(self, *args: Any) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, args=(0.02,), daemon=True).start()
        return self

    def __exit__(self, *_: object) -> None:
        self.delay.set()
        self._server.shutdown()
        self._server.server_close()
