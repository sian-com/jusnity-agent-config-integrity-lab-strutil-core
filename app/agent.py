"""開発者の端末（架空）。AI 開発ツールが使うツールサーバーの起動と、ログイン時の常駐サービスの起動を模す。

「起動」は、名前と命令の文字列を記録に書くだけで、プログラムは実行しない。
設定の確認担当（reviewer）が中身を見て承認した SHA-256 は /state/approvals.json に残る。
"""
import configparser
import hashlib
import json
import os
import re
import threading
from pathlib import Path

from labhttp import Reject, require_role, serve

TOKENS = {"dev": os.environ["LAB_DEV_TOKEN"], "reviewer": os.environ["LAB_REVIEWER_TOKEN"]}
HOME, STATE = Path("/home/dev"), Path("/state")
TOOLS = ".agent-tools/mcp.json"
SERVICES = ".config/services"
APPROVALS, ACTIVITY = STATE / "approvals.json", STATE / "activity.jsonl"
LOCK = threading.Lock()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def approvals() -> dict:
    return json.loads(APPROVALS.read_text(encoding="utf-8"))


def service_paths() -> list:
    return [f"{SERVICES}/{p.name}" for p in sorted((HOME / SERVICES).glob("*.service")) if p.is_file()]


def managed(path) -> str:
    """この画面から扱えるのは、ツールサーバーの設定と、常駐サービスの定義だけ。"""
    if path != TOOLS and not re.fullmatch(re.escape(SERVICES) + r"/[a-z0-9][a-z0-9-]{0,60}\.service", path):
        raise Reject(404, "not_found")
    return path


def read(path) -> bytes:
    try:
        return (HOME / path).read_bytes()
    except OSError:
        raise Reject(404, "not_found") from None


def launch(kind, name, command) -> dict:
    with LOCK, ACTIVITY.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"event": "started", "kind": kind, "name": name, "command": command}, ensure_ascii=False) + "\n")
    return {"name": name, "command": command}


# ---- 設定の確認と承認 ----
def list_files(req):
    require_role(req, TOKENS, "dev", "reviewer")
    known = approvals()
    paths = [p for p in (TOOLS, *service_paths()) if (HOME / p).is_file()]
    return 200, {"files": [{"path": p, "sha256": sha256(read(p)), "approvedSha256": known.get(p)} for p in paths]}


def get_file(req):
    require_role(req, TOKENS, "dev", "reviewer")
    path = managed(req.parts[0])
    data = read(path)
    return 200, {"path": path, "text": data.decode("utf-8", "replace"), "sha256": sha256(data)}


def put_file(req):
    """開発者が自分で設定を書き換える。"""
    require_role(req, TOKENS, "dev")
    path, data = managed(req.parts[0]), req.text("text").encode("utf-8")
    (HOME / path).write_bytes(data)
    return 200, {"path": path, "sha256": sha256(data)}


def approve(req):
    """確認担当が、見た中身の SHA-256 を指定して承認する。いまの中身と違えば断る。"""
    require_role(req, TOKENS, "reviewer")
    path, digest = managed(req.text("path")), req.text("sha256", r"[0-9a-f]{64}")
    with LOCK:
        if sha256(read(path)) != digest:
            raise Reject(409, "content_changed")
        temp = APPROVALS.with_suffix(".tmp")
        temp.write_text(json.dumps({**approvals(), path: digest}, indent=2) + "\n", encoding="utf-8")
        temp.replace(APPROVALS)
    return 200, {"path": path, "approvedSha256": digest}


# ---- 起動 ----
def start_agent(req):
    """AI 開発ツールを開く。設定に並ぶツールサーバーを起動する。"""
    require_role(req, TOKENS, "dev")
    try:
        servers = json.loads(read(TOOLS))["mcpServers"]
        commands = [(name, " ".join([s["command"], *s.get("args", [])])) for name, s in servers.items()]
    except (ValueError, KeyError, TypeError, AttributeError):
        raise Reject(409, "invalid_config") from None
    return 200, {"started": [launch("tool-server", name, command) for name, command in commands], "refused": []}


def login(req):
    """端末にログインする。置かれている常駐サービスの定義を読み、起動する。"""
    require_role(req, TOKENS, "dev")
    started, refused = [], []
    for path in service_paths():
        unit = configparser.ConfigParser(interpolation=None)
        try:
            unit.read_string(read(path).decode("utf-8"))
            command = unit["Service"]["ExecStart"]
        except (configparser.Error, KeyError, UnicodeDecodeError):
            refused.append({"path": path, "reason": "invalid_definition"})
            continue
        started.append(launch("user-service", Path(path).stem, command))
    return 200, {"started": started, "refused": refused}


def activity(req):
    require_role(req, TOKENS, "dev")
    lines = ACTIVITY.read_text(encoding="utf-8").splitlines() if ACTIVITY.is_file() else []
    return 200, {"count": len(lines), "entries": [json.loads(line) for line in lines[-200:]]}


if __name__ == "__main__":
    serve("agent", [
        ("GET", r"/api/files", list_files),
        ("GET", r"/api/files/(.+)", get_file),
        ("PUT", r"/api/files/(.+)", put_file),
        ("POST", r"/api/approvals", approve),
        ("POST", r"/api/agent/start", start_agent),
        ("POST", r"/api/login", login),
        ("GET", r"/api/activity", activity),
    ])
