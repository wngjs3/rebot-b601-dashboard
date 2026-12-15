#!/bin/sh
# 이디스에게 목소리로 말 걸기. faster-whisper 가 든 파이썬을 쓴다(없으면: pip install faster-whisper). 녹음은 sox(brew install sox)
cd "$(dirname "$0")/.." || exit 1
for PY in "$EDITH_PYTHON" python3 "$HOME"/.pyenv/versions/*/bin/python3 "$HOME"/.pyenv/versions/*/envs/*/bin/python3; do
  [ -n "$PY" ] && "$PY" -c "import faster_whisper" 2>/dev/null && exec "$PY" edith/listen.py "$@"
done
echo "faster-whisper 가 든 파이썬이 없습니다"; exit 1
