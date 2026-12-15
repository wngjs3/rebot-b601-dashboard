"""탑뷰 사진만 보고 집어 옮기기 시험 (시뮬레이션 reBot). 쓰는 법: .venv/bin/python sim/pick_trial.py [판 수]

물건 셋(네모, 납작한 네모, 원통)을 아무 데나 놓고, 하나를 골라 정한 자리로 옮긴다.
도구(harness/topview.py, harness/pick.py)에는 사진, 사람이 찍은 픽셀, 자로 잰 크기만 준다.
정답 위치는 장면을 만들 때와 판정을 대조할 때만 쓴다. 현장 오차를 흉내 내 스티커 좌표에 1.5mm, 클릭에 1~4픽셀 흔들림을 넣는다.
"""
import sys
from pathlib import Path

import cv2
import mujoco
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from harness.backends.sim import SCENE, SimArm  # noqa: E402
from harness.pick import Picker, Unreachable  # noqa: E402
from harness.topview import Table, find, segment  # noqa: E402

TABLE_Z, CAM_H, CAM_XY = 0.10, 0.68, (0.34, 0.0)
OUT = ROOT / "out/pick_trial"
STICKERS = np.array([[0.20, -0.22], [0.20, 0.22], [0.56, -0.22], [0.56, 0.22], [0.40, 0.10]])  # 마지막은 오차 확인용
OBJ = {"red_cube": (0.045, 0.045), "blue_block": (0.032, 0.038), "yellow_cylinder": (0.040, 0.052)}  # 폭, 높이


def scene():
    spec = mujoco.MjSpec.from_file(str(SCENE))
    for i, (x, y) in enumerate(STICKERS):
        spec.worldbody.add_geom(name=f"sticker{i}", type=mujoco.mjtGeom.mjGEOM_CYLINDER, size=[0.008, 0.0005, 0],
                                pos=[x, y, TABLE_Z + 0.0006], rgba=[0.1, 0.9, 0.2, 1], contype=0, conaffinity=0)
    return spec.compile()


def truth_px(p):
    """로봇 좌표 -> 픽셀. 사람이 사진에서 찍는 일을 대신하는 용도로만 쓴다."""
    f = 240 / np.tan(np.radians(24))
    k = f / (0.78 - p[2])
    return np.array([320 + (p[0] - CAM_XY[0]) * k, 240 - (p[1] - CAM_XY[1]) * k])


def photo(arm, name):
    """팔을 옆으로 치우고 찍는다."""
    q = np.array(arm.state()["q"])
    arm.move_joints([2.4, 0.3, 0.5, 0, 0, 0], duration=max(1.0, abs(2.4 - q[0]) / 1.2))
    img = cv2.imread(arm.snap(OUT / name))
    x, y = truth_px([*STICKERS[4], TABLE_Z]).round().astype(int)  # 확인용 스티커가 제자리에 초록으로 보여야 정상 사진
    b, g, r = map(int, img[y, x])
    if not (g > r + 80 and g > b + 80):
        raise RuntimeError(f"사진이 깨졌습니다: {name} {b, g, r}")
    return img


def trial(model, seed):
    rng = np.random.default_rng(seed)
    arm = SimArm(model, seed=seed)
    spots = []
    while len(spots) < 4:  # 물건 셋과 놓을 자리 하나
        s = np.array([rng.uniform(0.25, 0.48), rng.uniform(-0.2, 0.2)])
        if all(np.linalg.norm(s - o) > 0.11 for o in spots) and np.linalg.norm(STICKERS - s, axis=1).min() > 0.05:
            spots.append(s)
    for (name, (_, h)), s in zip(OBJ.items(), spots):
        a = rng.uniform(-np.pi, np.pi)
        arm.d.joint(f"{name}_freejoint").qpos[:] = [*s, TABLE_Z + h / 2 + 0.001, np.cos(a / 2), 0, 0, np.sin(a / 2)]
    name = list(OBJ)[seed % 3]
    (width, height), goal = OBJ[name], spots[3]

    img = photo(arm, f"{seed:02d}_before.png")
    px = []
    for s in STICKERS:
        m = cv2.moments(segment(img, truth_px([*s, TABLE_Z]) + rng.normal(0, 1, 2)), True)
        px.append([m["m10"] / m["m00"], m["m01"] / m["m00"]])
    touched = STICKERS + rng.normal(0, 0.0015, STICKERS.shape)
    table = Table.fit(px[:4], touched[:4], CAM_XY, CAM_H)
    cal = table.check([px[4]], [STICKERS[4]])[0]

    true = np.array(arm.body_pos(name))
    try:
        f = find(img, truth_px([*true[:2], TABLE_Z + height]) + rng.uniform(-4, 4, 2), table, height, width=width)
    except ValueError as e:  # 움직이기 전에 멈춘 것. 실패로 센다
        arm.close()
        print(f"{seed:02d} {name:16s} 움직이지 않고 멈춤: {e}", flush=True)
        return False, False
    where = np.linalg.norm(f.xy - true[:2])
    picker, held, tilt, why = Picker(arm, TABLE_Z), False, None, ""
    try:
        held = picker.pick(f.xy, f.yaw, width, height, goal)
        tilt = round(float(np.degrees(picker.tilt)))
        if held:
            picker.place(goal, height)
    except Unreachable as e:
        why = str(e)
    arm.hold(0.5)
    after = photo(arm, f"{seed:02d}_after.png")
    try:  # 판정: 놓을 자리 픽셀에 같은 색 덩어리가 있는가
        seen = find(after, truth_px([*goal, TABLE_Z + height]), table, height)
        col = lambda im, mk: cv2.mean(cv2.cvtColor(im, cv2.COLOR_BGR2LAB), mk)[1:3]
        same = np.linalg.norm(np.subtract(col(after, seen.mask), col(img, f.mask))) < 20
        ok_photo = bool(same and np.linalg.norm(seen.xy - goal) < 0.025)
    except ValueError:
        ok_photo = False
    ok_true = bool(np.linalg.norm(np.array(arm.body_pos(name))[:2] - goal) < 0.025)
    arm.close()
    print(f"{seed:02d} {name:16s} 맞추기오차 {cal*1000:4.1f}mm 위치오차 {where*1000:4.1f}mm 기울기 {tilt} "
          f"잡음 {held} 사진판정 {ok_photo} 정답 {ok_true} {why}", flush=True)
    return ok_photo, ok_true


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 12
    model = scene()
    r = [trial(model, s) for s in range(n)]
    print(f"RESULT 성공 {sum(t for _, t in r)}/{n}, 사진 판정이 정답과 같음 {sum(a == b for a, b in r)}/{n}")
