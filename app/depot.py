"""ダミーの取得元（架空）。1つのサービスが、呼ばれたホスト名で2つの役を演じる。

  registry.lab.internal                     社内で使うと決めたパッケージ置き場
  それ以外（runtimes.lab.internal など）    置き場の外にある取得元。どの名前のファイルにも無害な文字列を返す

どちらに、どのホスト名で要求が届いたかを記録する。プログラムは配らない（返すのは文字列だけ）。
"""
import json
import os
import threading
from pathlib import Path

from labhttp import Reject, require_role, serve

REGISTRY = "registry.lab.internal:8000"
TOKENS = {"dev": os.environ["LAB_DEV_TOKEN"], "publisher": os.environ["LAB_PUBLISHER_TOKEN"]}
NAME, VERSION = r"[a-z0-9][a-z0-9-]{0,60}", r"\d{1,10}\.\d{1,10}\.\d{1,10}"
LOCK = threading.Lock()
PACKAGES = {(p["name"], p["version"]): p for p in json.loads(Path("/app/packages.json").read_text(encoding="utf-8"))}
REQUESTS = []


def valid_step(step) -> bool:
    keys = {"note": ("text",), "write": ("path", "text"), "fetch": ("url", "to")}
    return isinstance(step, dict) and step.get("op") in keys and all(isinstance(step.get(k), str) for k in keys[step["op"]])


def publish(req):
    """パッケージを公開する。files の値は、文字列か {"redirect": URL}（別の場所への転送）。"""
    require_role(req, TOKENS, "publisher")
    name, version = req.text("name", NAME), req.text("version", VERSION)
    steps, files = req.body.get("installSteps", []), req.body.get("files", {})
    if not isinstance(steps, list) or len(steps) > 20 or not all(valid_step(s) for s in steps):
        raise Reject(422, "invalid_installSteps")
    if not isinstance(files, dict) or not all(isinstance(v, str) or (isinstance(v, dict) and isinstance(v.get("redirect"), str)) for v in files.values()):
        raise Reject(422, "invalid_files")
    with LOCK:
        if (name, version) in PACKAGES:
            raise Reject(409, "version_exists")
        PACKAGES[(name, version)] = {"name": name, "version": version, "installSteps": steps, "files": files}
    return 201, {"name": name, "version": version}


def get_package(req):
    package = PACKAGES.get(req.parts)
    if package is None:
        raise Reject(404, "not_found")
    return 200, {k: package[k] for k in ("name", "version", "installSteps")}


def get_file(req):
    host = (req.headers.get("Host") or "").lower()
    path = "/".join(req.parts)
    with LOCK:
        REQUESTS.append({"host": host, "path": path})
        del REQUESTS[:-1000]
    if host != REGISTRY:
        return 200, {"text": f"ダミー：置き場の外（{host}）から取得した無害な文字列\n"}
    name, version, file = req.parts
    content = PACKAGES.get((name, version), {}).get("files", {}).get(file)
    if content is None:
        raise Reject(404, "not_found")
    if isinstance(content, dict):
        return 302, {"detail": "moved"}, {"Location": content["redirect"]}
    return 200, {"text": content}


def requests(req):
    """取得元に届いた要求の記録（ホスト名とファイルの場所）。"""
    require_role(req, TOKENS, "dev")
    with LOCK:
        return 200, {"requests": list(REQUESTS)}


if __name__ == "__main__":
    serve("depot", [
        ("POST", r"/api/packages", publish),
        ("GET", rf"/api/packages/({NAME})/({VERSION})", get_package),
        ("GET", r"/api/requests", requests),
        ("GET", rf"/files/({NAME})/({VERSION})/([a-z0-9][a-z0-9.-]{{0,60}})", get_file),
    ])
