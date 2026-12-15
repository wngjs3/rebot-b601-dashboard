#!/bin/sh
# 이디스와 대화하기. 먼저 다른 창에서 진행자를 켠다: python3 edith/edith.py
#   ./edith/talk.sh                 계속 대화
#   ./edith/talk.sh "안녕!"          한 번만 말하기
cd "$(dirname "$0")" || exit 1
curl -s -m 2 http://127.0.0.1:8090/status >/dev/null || { echo "진행자가 꺼져 있습니다. 먼저: python3 edith/edith.py"; exit 1; }
set -- "$@"
A='approval_mode="approve"'
run() {
  codex "$@" -m "${EDITH_MODEL:-gpt-6.3-astra}" -c 'model_reasoning_effort="low"' -s read-only \
    -c 'mcp_servers.edith.command="python3"' -c "mcp_servers.edith.args=[\"$PWD/edith_mcp.py\"]" \
    -c "mcp_servers.edith.tools.edith.$A" -c "mcp_servers.edith.tools.edith_stop.$A" -c "mcp_servers.edith.tools.edith_status.$A"
}
phase() { curl -s -m 2 -X POST http://127.0.0.1:8090/phase -d "{\"phase\":\"$1\"}" >/dev/null; }
if [ $# -eq 0 ]; then run; else phase think; printf '%s' "$*" | run exec --skip-git-repo-check --ephemeral -; phase idle; fi
