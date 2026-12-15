#!/bin/sh
# 춤 노래를 맥 스피커로도 낸다. 춤(dance_loop.py)이 돌고 있는 동안만
cd "$(dirname "$0")/.." || exit 1
while pgrep -f "edith/dance_loop.py" >/dev/null; do afplay edith/sfx/dance.wav; done
