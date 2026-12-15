#!/bin/sh
# 실물 데모 시작. 사람이 팔 주변을 비우고 비상 정지를 누를 사람이 선 뒤에만 실행한다.   ./edith/start_real.sh [분]
cd "$(dirname "$0")/.." || exit 1
mkdir -p out; M="${1:-8}"; P=$(lsof -ti tcp:8090 -sTCP:LISTEN); [ -n "$P" ] && kill $P && sleep 1.5
REBOT_SIZE=0.5 REBOT_PACE=0.5 REBOT_SKIP=yay,wake REBOT_SOFT=dance,laugh,pout nohup python3 -B edith/edith.py --robot http://127.0.0.1:8000 --real-minutes "$M" --speaker phone $3 > out/edith.log 2>&1 &
sleep 3
nohup python3 -u -B edith/real_demo.py "$M" $2 > out/real_demo.log 2>&1 &
