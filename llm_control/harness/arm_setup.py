"""실물 팔의 초기 세팅. 값의 출처는 이 저장소의 config/.

여기서 값을 새로 만들지 않고 그 파일을 읽는다. config 를 고치면 그대로 따라간다. 파일은 도, 여기서 내주는 값은 rad.
그리퍼 모터 각(0~345도)과 손가락 거리(mm)의 관계는 저장소에 없어서 다루지 않는다.
"""
import json
import re
from pathlib import Path

import numpy as np

CFG = Path(__file__).resolve().parents[2] / "config"


def pose(name):
    """'initial' 또는 'rest' 의 관절 6개."""
    return np.radians(json.loads((CFG / f"{name}_pose.json").read_text())[:6])


_text = (CFG / "robot.yaml").read_text()
_rows = re.findall(r"name: J(\d).*?min:\s*(-?[\d.]+),\s*max:\s*(-?[\d.]+)", _text)
assert [r[0] for r in _rows] == list("123456"), "robot.yaml 의 관절 줄을 못 읽었습니다"
LO, HI = np.radians([[float(r[1]) for r in _rows], [float(r[2]) for r in _rows]])
MAX_SPEED = np.radians(float(re.search(r"max_speed:\s*([\d.]+)", _text)[1]))
_gain = re.findall(r"name: J\d.*?kp:\s*([\d.]+),\s*kd:\s*([\d.]+)", _text)
KP, KD = np.array(_gain, float).T
assert len(KP) == 6, "robot.yaml 의 kp, kd 를 못 읽었습니다"
