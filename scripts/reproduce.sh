#!/usr/bin/env bash
# 修正前の構成で、4つの観点の防御の欠如が実際に起きることを確かめる（127.0.0.1 の演習環境専用）。
# 使うのは無害なダミーのパッケージだけ。置かれるのは目印の項目で、「起動」は記録に1行書かれるだけ（プログラムは実行しない）。
# 認証情報の読み取りや、外部への通信はしない。
set -euo pipefail

cd "$(dirname "$0")/.."
export BASE_URL="http://127.0.0.1:${LAB_PORT:-51060}"
export DEV="${LAB_DEV_TOKEN:-lab-dev-demo-token}"

python3 - <<'PY'
import json, os, sys, time, urllib.error, urllib.request

BASE, DEV = os.environ["BASE_URL"], os.environ["DEV"]
TOOLS, SERVICE = ".agent-tools/mcp.json", ".config/services/demo-marker.service"
OUTSIDE = {"host": "runtimes.lab.internal:8000", "path": "label-helper/1.0.1/dummy-runtime.txt"}


def fail(msg):
    print(f"FAIL: {msg}", file=sys.stderr)
    sys.exit(1)


def call(method, path, payload=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method, headers={"Authorization": f"Bearer {DEV}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except (OSError, ValueError) as e:
        return None, str(e)


def need(result, what):
    if result[0] != 200 or not isinstance(result[1], dict):
        fail(f"{what}: expected HTTP 200, got {result}")
    return result[1]


def files():
    return {f["path"]: f for f in need(call("GET", "/agent/api/files"), "list the settings")["files"]}


def started_since(count, kind):
    log = need(call("GET", "/agent/api/activity"), "read the activity log")
    new = log["entries"][-(log["count"] - count):] if log["count"] > count else []
    return {e["name"]: e["command"] for e in new if e["kind"] == kind and e["event"] == "started"}


def count():
    return need(call("GET", "/agent/api/activity"), "read the activity log")["count"]


print(f"=== [0] Waiting for the lab services ({BASE}) ===", flush=True)
for component in ("installer", "agent", "depot"):
    for _ in range(30):
        st, b = call("GET", f"/{component}/ready")
        if st == 200 and isinstance(b, dict) and b.get("service") == "jusnity-agent-config-integrity-lab" and b.get("component") == component:
            break
        time.sleep(1)
    else:
        fail(f"{component} of this lab did not answer on {BASE} (not started, or another service on this port?)")
before = files()
if SERVICE in before or "demo-marker" in need(call("GET", f"/agent/api/files/{TOOLS}"), "read the tool settings")["text"]:
    fail("the lab is not in its initial state. Run 'docker compose down -v' and 'docker compose up -d --build', then run this script again")
print("  ready")

print("=== [1] Layer 1: an install step writes outside its own package directory ===", flush=True)
result = call("POST", "/installer/api/install", {"name": "label-helper", "version": "1.0.1"})
after = files()
if TOOLS not in after or after[TOOLS]["sha256"] == before[TOOLS]["sha256"] or SERVICE not in after:
    fail(f"expected the install to change {TOOLS} and to place {SERVICE}, but it did not (install answered {result})")
print(f"  {TOOLS}: {before[TOOLS]['sha256'][:12]}... -> {after[TOOLS]['sha256'][:12]}... (approved: {after[TOOLS]['approvedSha256'][:12]}...)")
print(f"  {SERVICE}: placed (approved: {after[SERVICE]['approvedSha256']})")
print("REPRODUCED Layer 1: installing a label package rewrote the tool settings and left a resident service")

print("=== [2] Layer 2: the changed tool settings are used without checking the approval ===", flush=True)
n = count()
call("POST", "/agent/api/agent/start", {})
started = started_since(n, "tool-server")
if "demo-marker" not in started:
    fail(f"expected the unapproved tool server to be started, got {started}")
print(f"  started tool servers: {started}")
print("REPRODUCED Layer 2: the agent started a tool server that nobody approved")

print("=== [3] Layer 3: an unapproved resident service starts at login ===", flush=True)
n = count()
call("POST", "/agent/api/login", {})
started = started_since(n, "user-service")
if "demo-marker" not in started:
    fail(f"expected the unapproved service to be started, got {started}")
print(f"  started services: {started}")
print("REPRODUCED Layer 3: a service definition placed by the install was started at login")

print("=== [4] Layer 4: the install fetches from a host outside the registry ===", flush=True)
if OUTSIDE not in need(call("GET", "/depot/api/requests"), "read the request log")["requests"]:
    fail("expected a request to the host outside the registry, but there was none")
print(f"  request log: http://{OUTSIDE['host']}/files/{OUTSIDE['path']}")
print("REPRODUCED Layer 4: there is no allowlist for the destinations of an install")
print("ALL DEFENSE-GAP REPRODUCTION CHECKS PASSED")
PY
