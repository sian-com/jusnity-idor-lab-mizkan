#!/usr/bin/env bash
# 修正済み構成（solution）で、4つの層が独立に直っていることを実機で確かめる。
# 1項目でも期待と異なれば非ゼロ終了。自分の端末の 127.0.0.1 のこのラボだけを相手にする。
set -euo pipefail

cd "$(dirname "$0")/.."
PORT="${LAB_PORT:-18320}"
BASE_URL="http://127.0.0.1:${PORT}"

for cmd in curl python3 docker; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "ERROR: required command not found: ${cmd}" >&2
    exit 1
  fi
done

echo "=== [0] ready の確認 (${BASE_URL}/ready) ==="
ready_ok=0
for _ in $(seq 1 30); do
  resp="$(curl -fsS -m 2 "${BASE_URL}/ready" 2>/dev/null || true)"
  if printf '%s' "$resp" | python3 -c 'import json,sys
try: d=json.load(sys.stdin)
except Exception: sys.exit(1)
sys.exit(0 if isinstance(d,dict) and d.get("service")=="jusnity-lab-b2-03" and d.get("variant")=="hardened-solution" else 1)' 2>/dev/null; then
    ready_ok=1
    break
  fi
  sleep 1
done
if [[ "$ready_ok" -ne 1 ]]; then
  echo "ERROR: jusnity-lab-b2-03 (hardened-solution) が ${BASE_URL} で ready になりません" >&2
  exit 1
fi
echo "OK [0]: service=jusnity-lab-b2-03 variant=hardened-solution が応答"

python3 -I scripts/verify_fixed.py "$BASE_URL"
echo "ALL FIXED VERIFICATION CHECKS PASSED"
