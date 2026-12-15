#!/bin/sh
# 파이썬 3.12 환경을 이 폴더 안에 만든다. uv 가 있어야 한다: https://docs.astral.sh/uv/
set -e
cd "$(dirname "$0")"
uv venv --allow-existing --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python -c "import dream, mujoco; print('준비됨: mujoco', mujoco.__version__)"
