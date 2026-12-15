#!/bin/sh
# Aria Gen 2 실시간 뷰어 실행. Aria SDK 가 설치된 파이썬(기본: ~/DEV/aria_gen2/.venv25)을 쓴다.
# SDK 가 스트리밍 시작 직후 가끔 스스로 죽는다(눈 카메라 프레임 처리 중 segfault).
# 그래서 비정상 종료면 다시 띄운다. Ctrl+C 나 정상 종료(코드 0)면 그대로 끝낸다.
ARIA_PY="${ARIA_PY:-$HOME/DEV/aria_gen2/.venv25/bin/python}"
trap 'exit 0' INT TERM
while :; do
    "$ARIA_PY" "$(dirname "$0")/viewer.py" "$@"
    code=$?
    [ "$code" -eq 0 ] && exit 0
    echo "$(date +%H:%M:%S) 뷰어가 비정상 종료됨 (코드 $code) — 2초 뒤 다시 시작"
    sleep 2
done
