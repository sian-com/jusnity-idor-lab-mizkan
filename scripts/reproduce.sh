#!/usr/bin/env bash
# 脆弱性のある構成（main）で、4つの不備がローカルの架空データに対して観測できることを確かめる。
# 自分の端末の 127.0.0.1 で動かしたこのラボだけを相手にする。第三者のシステムに向けて実行しない。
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

# 判定本体（check_repro.py）は Python 3.9 以降で動く。古い python3 のまま進めて途中で落ちないよう先に確かめる。
if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)'; then
  echo "ERROR: python3 は 3.9 以降が必要です（現在: $(python3 --version 2>&1)）" >&2
  exit 1
fi

echo "=== [0] ready の確認 (${BASE_URL}/ready) ==="
ready_ok=0
for _ in $(seq 1 30); do
  resp="$(curl -fsS -m 2 "${BASE_URL}/ready" 2>/dev/null || true)"
  if printf '%s' "$resp" | python3 -c 'import json,sys
try: d=json.load(sys.stdin)
except Exception: sys.exit(1)
sys.exit(0 if isinstance(d,dict) and d.get("service")=="jusnity-lab-b2-03" and d.get("members_seeded")==4 else 1)' 2>/dev/null; then
    ready_ok=1
    break
  fi
  sleep 1
done
if [[ "$ready_ok" -ne 1 ]]; then
  echo "ERROR: jusnity-lab-b2-03 が ${BASE_URL} で ready になりません（同じポートに別サービスがいないか、docker compose up -d --build 済みかを確認）" >&2
  exit 1
fi
echo "OK [0]: service=jusnity-lab-b2-03 が応答"

python3 -I scripts/check_repro.py "$BASE_URL"
echo "ALL VULNERABILITY OBSERVATION CHECKS PASSED"
