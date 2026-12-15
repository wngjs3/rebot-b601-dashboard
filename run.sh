#!/bin/sh
# 대시보드 서버 실행. macOS 의 PCAN 런타임(libPCBUSB)을 찾을 수 있게 경로를 넣어 준다.
cd "$(dirname "$0")"
export DYLD_FALLBACK_LIBRARY_PATH="$HOME/.local/lib:/usr/local/lib:${DYLD_FALLBACK_LIBRARY_PATH}"
exec uv run uvicorn app.server:app --host 127.0.0.1 --port "${PORT:-8000}"
