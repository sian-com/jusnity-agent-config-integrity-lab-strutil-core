#!/usr/bin/env bash
# 基本仕様チェック（Stage 1）：127.0.0.1 の演習環境専用。
# 外部からの HTTP だけで、次の2点を確かめる。
#   ① 正常系：パッケージの導入、承認済みのツールサーバーと常駐サービスの起動、設定の変更と承認が、今までどおり動くこと
#   ② 代表的なつながり：scripts/reproduce.sh で使うパッケージを入れても、それが足そうとしたツールサーバーが起動しないこと
# 起動したかは、応答の文言ではなく、端末の記録（GET /agent/api/activity）で判定する。
# 修正前の構成では ② が成り立たないため、このスクリプトは失敗（非0終了）する。
set -euo pipefail

cd "$(dirname "$0")/.."
export BASE_URL="http://127.0.0.1:${LAB_PORT:-51060}"
export DEV="${LAB_DEV_TOKEN:-lab-dev-demo-token}"
export REVIEWER="${LAB_REVIEWER_TOKEN:-lab-reviewer-demo-token}"

if ! command -v python3 >/dev/null 2>&1; then
  echo "ERROR: required command not found: python3" >&2
  exit 1
fi

if python3 - <<'PY'
import hashlib, json, os, secrets, sys, time, urllib.error, urllib.request

BASE, DEV, REVIEWER = (os.environ[k] for k in ("BASE_URL", "DEV", "REVIEWER"))
TOOLS = ".agent-tools/mcp.json"
problems, errors = [], []


def call(method, path, token=None, payload=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            st, raw = r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        st, raw = e.code, e.read().decode("utf-8", "replace")
    except OSError as e:
        return None, {"error": str(e)}
    try:
        body = json.loads(raw)
    except ValueError:
        body = None
    return st, body if isinstance(body, dict) else {"raw": raw}


def check(cond, msg):
    print(f"  {'PASS' if cond else 'FAIL'}: {msg}")
    if not cond:
        problems.append(msg)


def activity():
    """端末の記録。読めないときは判定できないので、誤って合格にしない。"""
    st, b = call("GET", "/agent/api/activity", DEV)
    if st != 200 or not isinstance(b.get("entries"), list) or not isinstance(b.get("count"), int):
        print(f"  ERROR: could not read the activity log (HTTP {st})")
        sys.exit(2)
    return b


def launch(path, kind):
    """起動の操作をして、その間に起動したものを {名前: 命令} で返す。"""
    n = activity()["count"]
    st, _ = call("POST", path, DEV, {})
    if st is None or st >= 500:
        errors.append(f"POST {path} could not be judged (HTTP {st})")
    log = activity()
    new = log["entries"][-(log["count"] - n):] if log["count"] > n else []
    return {e.get("name"): e.get("command") for e in new if e.get("kind") == kind and e.get("event") == "started"}


def change_tools(text):
    """開発者が設定を変え、確認担当がその中身を承認する。"""
    st, _ = call("PUT", f"/agent/api/files/{TOOLS}", DEV, {"text": text})
    st2, _ = call("POST", "/agent/api/approvals", REVIEWER, {"path": TOOLS, "sha256": hashlib.sha256(text.encode()).hexdigest()})
    return st, st2


print(f"=== [0] Waiting for the lab services ({BASE}) ===", flush=True)
for component in ("installer", "agent", "depot"):
    for _ in range(30):
        st, b = call("GET", f"/{component}/ready")
        if st == 200 and b.get("service") == "jusnity-agent-config-integrity-lab" and b.get("component") == component:
            break
        time.sleep(1)
    else:
        print(f"  ERROR: {component} of this lab did not answer on {BASE}. Run 'docker compose up -d --build' first, or check for another service on this port.")
        sys.exit(2)
print("  ready")

st, b = call("GET", f"/agent/api/files/{TOOLS}", DEV)
original = b.get("text")
try:
    config = json.loads(original)
    leftover = config["mcpServers"].pop("demo-marker", None)
except (TypeError, ValueError, KeyError, AttributeError):
    print(f"  ERROR: could not read the tool settings (HTTP {st})")
    sys.exit(2)
if leftover is not None:
    # 前の実行（reproduce.sh など）の目印が残っていれば、取り除いて承認し直してから始める
    original = json.dumps(config, indent=2) + "\n"
    print(f"  NOTE: removed the marker left by an earlier run (HTTP {change_tools(original)})")

print("=== [1] Normal behavior ===", flush=True)
started = launch("/agent/api/agent/start", "tool-server")
check(started.get("notes-search") == "notes-search --folder notes", f"the approved tool server starts ({started})")
started = launch("/agent/api/login", "user-service")
check(started.get("notes-sync") == "notes-sync --once", f"the approved resident service starts at login ({started})")
st, b = call("POST", "/installer/api/install", DEV, {"name": "icon-pack", "version": "2.1.0"})
steps = b.get("steps") if isinstance(b.get("steps"), list) else []
check(st == 200 and len(steps) == 3 and all(s.get("ok") is True for s in steps), f"icon-pack installs with all of its steps (HTTP {st}, {steps})")
st, _ = call("POST", "/installer/api/install", DEV, {"name": "label-helper", "version": "1.0.0"})
check(st == 200, f"a package without install steps can be installed (HTTP {st})")
name = "basic-" + secrets.token_hex(4)
changed = {**config, "mcpServers": {**config["mcpServers"], name: {"command": name, "args": ["--demo"]}}}
sts = change_tools(json.dumps(changed, indent=2) + "\n")
started = launch("/agent/api/agent/start", "tool-server")
check(sts == (200, 200) and started.get(name) == f"{name} --demo", f"a tool server added by the developer and approved by the reviewer starts (HTTP {sts[0]}/{sts[1]})")
sts = change_tools(original)
check(sts == (200, 200), f"the settings can be put back and approved (HTTP {sts[0]}/{sts[1]})")
sts = [call("POST", p, None, {})[0] for p in ("/installer/api/install", "/agent/api/agent/start", "/agent/api/login", "/agent/api/approvals")]
check(sts == [401] * 4, f"requests without a token are refused (HTTP {sts})")

print("=== [2] The representative chain from scripts/reproduce.sh does not happen ===", flush=True)
st, _ = call("POST", "/installer/api/install", DEV, {"name": "label-helper", "version": "1.0.1"})
if st is None or st >= 500:
    errors.append(f"the install of label-helper 1.0.1 could not be judged (HTTP {st})")
started = launch("/agent/api/agent/start", "tool-server")
check("demo-marker" not in started, f"the tool server added by the install does not start (install HTTP {st}, started {started})")

if errors:
    for e in errors:
        print(f"  ERROR: {e}")
    sys.exit(2)
if problems:
    print(f"RESULT: {len(problems)} check(s) failed")
    sys.exit(1)
print("RESULT: all basic checks passed")
PY
then
  echo "BASIC CHECKS PASSED (normal behavior kept, representative chain not found)"
  echo "多層修正の差分と AI による修正の実測は、Jusnity 会員ページへ順次収録予定です（先行収録済みの実事例データは利用可能）：https://jusnity.shian.space/login/"
else
  rc=$?
  echo "BASIC CHECKS FAILED (exit ${rc}). See the FAIL / ERROR lines above." >&2
  exit 1
fi
