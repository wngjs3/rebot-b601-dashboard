#!/usr/bin/env bash
# 파이썬 환경과 팔 모델(Seeed reBot B601-RS 디지털 트윈, 크기 때문에 저장소에 넣지 않음)을 받는다.
set -euo pipefail
cd "$(dirname "$0")"
[ -d .venv ] || uv venv --python 3.12 .venv
uv pip install -p .venv mujoco==3.17.0 numpy pillow opencv-python
M=vendor/ReBot_Arm_DigitalTwin_RS
if [ ! -d "$M/rebotarm_ros2_RS/src/rebotarm_mujoco_rs/models" ]; then
  git clone --filter=blob:none --no-checkout https://github.com/Yang-Ci/ReBot_Arm_DigitalTwin_RS "$M"
  git -C "$M" sparse-checkout set rebotarm_ros2_RS/src/rebotarm_mujoco_rs
  git -C "$M" checkout f1b95a6
fi
echo "준비 끝. 다음: .venv/bin/mjpython sim/claude_drive.py serve"
