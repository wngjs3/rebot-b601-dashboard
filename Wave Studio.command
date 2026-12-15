#!/bin/zsh
set -eu
cd "${0:A:h}"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
port=8765
url="http://rebot-wave.localhost:$port/"
if lsof -nP -iTCP:$port -sTCP:LISTEN >/dev/null; then
  if ! curl -fsS --max-time 3 "http://127.0.0.1:$port/" | grep -q 'reBot · Wave Studio'; then
    echo "8765 포트를 다른 프로그램이 사용 중입니다."
    exit 1
  fi
  aside-local rebot-wave "$port"
  exit
fi
if [[ ! -x .wave-env/bin/python || ! -f wave_bridge/web/node_modules/three/build/three.module.min.js ]]; then
  echo "wave_bridge/README.md에 따라 Python 환경과 Three.js를 먼저 준비해 주세요."
  exit 1
fi
if [[ -z "${OPENAI_API_KEY:-}" ]]; then
  echo "OPENAI_API_KEY가 없습니다. 인사 미리보기만 사용할 수 있습니다."
fi
(
  for i in {1..40}; do
    if curl -fsS --max-time 2 "http://127.0.0.1:$port/" 2>/dev/null | grep -q 'reBot · Wave Studio'; then
      aside-local rebot-wave "$port" || echo "$url"
      exit
    fi
    sleep 0.25
  done
) &
exec .wave-env/bin/python -Bu wave_bridge/studio.py
