"""4つのサービスで共通の、小さな HTTP の部品（Python の標準ライブラリだけ）。"""
import hmac
import json
import re
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

SERVICE = "jusnity-agent-config-integrity-lab"
SEED = "agent-config-v1"
MAX_BODY = 64 * 1024


class Reject(Exception):
    def __init__(self, status, detail):
        super().__init__(detail)
        self.status, self.detail = status, detail


class Request:
    def __init__(self, headers, body, parts):
        self.headers, self.body, self.parts = headers, body, parts

    def text(self, key, pattern=None):
        value = self.body.get(key)
        if not isinstance(value, str) or (pattern and not re.fullmatch(pattern, value)):
            raise Reject(422, f"invalid_{key}")
        return value


def same_token(given, expected) -> bool:
    """空のトークンは、設定が空でも一致させない。"""
    return bool(given) and bool(expected) and hmac.compare_digest(given.encode(), expected.encode())


def require_role(req, tokens, *roles):
    """tokens は {役割: トークン}。知らないトークンは 401、役割が違えば 403。"""
    scheme, _, given = (req.headers.get("Authorization") or "").partition(" ")
    given = given.strip() if scheme.lower() == "bearer" else ""
    role = next((r for r, t in tokens.items() if same_token(given, t)), None)
    if role is None:
        raise Reject(401, "unauthorized")
    if role not in roles:
        raise Reject(403, "forbidden")
    return role


def serve(component, routes, port=8000):
    """routes は (メソッド, 経路の正規表現, 関数) の一覧。関数は (ステータス, 応答) を返す。"""
    table = [(method, re.compile(pattern), fn) for method, pattern, fn in routes]

    class Handler(BaseHTTPRequestHandler):
        def answer(self, status, body, headers=None):
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            for key, value in (headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(data)

        def read_body(self):
            try:
                size = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                raise Reject(400, "invalid_length") from None
            if not 0 <= size <= MAX_BODY:
                raise Reject(413, "too_large")
            raw = self.rfile.read(size)
            try:
                body = json.loads(raw) if raw else {}
            except ValueError:
                raise Reject(400, "invalid_json") from None
            if not isinstance(body, dict):
                raise Reject(400, "invalid_json")
            return body

        def handle_request(self):
            path = urlsplit(self.path).path
            try:
                body = self.read_body()
                if (self.command, path) == ("GET", "/ready"):
                    return self.answer(200, {"service": SERVICE, "component": component, "seed": SEED, "instance": socket.gethostname()})
                for method, pattern, fn in table:
                    found = pattern.fullmatch(path)
                    if found and method == self.command:
                        return self.answer(*fn(Request(self.headers, body, found.groups())))
                raise Reject(404, "not_found")
            except Reject as e:
                return self.answer(e.status, {"detail": e.detail})
            except Exception as e:  # noqa: BLE001
                print(f"{component}: {self.command} {path}: {type(e).__name__}", flush=True)
                return self.answer(500, {"detail": "internal_error"})

        do_GET = do_POST = do_PUT = handle_request

        def log_message(self, *_args):
            pass

    print(f"{component}: listening on {port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
