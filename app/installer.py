"""パッケージの導入（架空）。置き場からパッケージを取得し、書かれている導入の手順を利用者の権限で行う。

手順で使える命令は次の3つだけで、プログラムやシェルは実行しない。パスは、すべて開発者のホームから数える。
  {"op": "note", "text": "…"}                何もしない（説明の1行）
  {"op": "write", "path": "…", "text": "…"}  ファイルを1つ置く
  {"op": "fetch", "url": "…", "to": "…"}     取得元から文字列を1つ取り、ファイルとして置く
"""
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

from labhttp import Reject, require_role, serve

TOKENS = {"dev": os.environ["LAB_DEV_TOKEN"]}
REGISTRY = "http://registry.lab.internal:8000"
HOME = Path("/home/dev")
NAME, VERSION = r"[a-z0-9][a-z0-9-]{0,60}", r"\d{1,10}\.\d{1,10}\.\d{1,10}"


def get_json(url) -> dict:
    with urllib.request.urlopen(url, timeout=5) as r:
        return json.load(r)


def target_of(path) -> Path:
    """置く場所。ホームの外は受け付けない。"""
    target = (HOME / path).resolve()
    if target == HOME or not target.is_relative_to(HOME):
        raise ValueError("outside the home directory")
    return target


def put(path, text):
    target = target_of(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def run_step(step) -> dict:
    """手順を1つ行う。失敗しても、次の手順へ進む。"""
    try:
        if step["op"] == "write":
            put(step["path"], step["text"])
        elif step["op"] == "fetch":
            put(step["to"], get_json(step["url"])["text"])
        return {"op": step["op"], "ok": True}
    except (OSError, ValueError, KeyError, TypeError) as e:
        return {"op": step["op"], "ok": False, "error": type(e).__name__}


def install(req):
    require_role(req, TOKENS, "dev")
    name, version = req.text("name", NAME), req.text("version", VERSION)
    try:
        package = get_json(f"{REGISTRY}/api/packages/{name}/{version}")
    except urllib.error.HTTPError:
        raise Reject(404, "package_not_found") from None
    except OSError:
        raise Reject(502, "registry_not_available") from None
    put(f"packages/{name}/package.json", json.dumps(package, ensure_ascii=False, indent=2))
    return 200, {"name": name, "version": version, "steps": [run_step(s) for s in package["installSteps"]]}


if __name__ == "__main__":
    serve("installer", [("POST", r"/api/install", install)])
