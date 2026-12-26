"""演習者（127.0.0.1）からの要求を、内側の3つのサービスへ渡すだけの入口。設定もパッケージも扱わない。"""
import json
import urllib.error
import urllib.request

from labhttp import Reject, serve

UPSTREAMS = {"installer": "http://installer:8000", "agent": "http://agent:8000", "depot": "http://depot:8000"}


def forward(method):
    def handler(req):
        service, rest = req.parts
        data = json.dumps(req.body).encode("utf-8") if method != "GET" else None
        out = urllib.request.Request(f"{UPSTREAMS[service]}/{rest}", data=data, method=method)
        if req.headers.get("Authorization") is not None:
            out.add_header("Authorization", req.headers["Authorization"])
        try:
            with urllib.request.urlopen(out, timeout=30) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)
        except (OSError, ValueError):
            raise Reject(502, "service_not_available") from None
    return handler


if __name__ == "__main__":
    path = r"/(installer|agent|depot)/(ready|api/[A-Za-z0-9._/-]+)"
    serve("gateway", [(m, path, forward(m)) for m in ("GET", "POST", "PUT")])
