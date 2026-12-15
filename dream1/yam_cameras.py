"""손목 카메라가 없으면 Dream-1 이 어떻게 달라지는지 본다. Dream Labs 의 YAM 두 팔 예제를 그대로 쓴다(크레딧 사용).

  .venv/bin/python yam_cameras.py all 90            카메라 세 대
  .venv/bin/python yam_cameras.py top 90            위 카메라만. 손목 화면은 검게 보낸다
  .venv/bin/mjpython yam_cameras.py top 90 window   창으로 보기(맥)
"""
import importlib.util
import sys
from pathlib import Path

import mujoco
import numpy as np

ROOT = Path(__file__).resolve().parent
EX = Path(next(iter(importlib.util.find_spec("dream_examples").submodule_search_locations))) / "yam_mujoco"
sys.path.insert(0, str(EX))

import dream_control  # noqa: E402
from yam_env import YamEnv  # noqa: E402
from PIL import Image  # noqa: E402

mode = sys.argv[1] if len(sys.argv) > 1 else "top"
seconds = sys.argv[2] if len(sys.argv) > 2 else "90"
window = "window" in sys.argv[3:]

env = YamEnv()
real_images = env.images


def images():
    out = real_images()
    if mode == "top":
        for name in ("left", "right"):
            out[name] = np.zeros_like(out[name])
    return out


env.images = images


def aim_top(viewer):
    """창 시점을 모델이 보는 탑뷰 카메라에 고정한다."""
    viewer.cam.type = mujoco.mjtCamera.mjCAMERA_FIXED
    viewer.cam.fixedcamid = env.model.camera("top").id


dream_control.aim_viewer = aim_top
start = env.data.body("apple").xpos.copy()
try:
    dream_control.main([*([] if window else ["--headless"]), "--quiet", "--seconds", seconds, "--task", "put apple into the bowl"], shared_env=env)
finally:
    apple, bowl = env.data.body("apple").xpos.copy(), env.data.body("bowl").xpos.copy()
    dist = float(np.linalg.norm(apple[:2] - bowl[:2]))
    moved = float(np.linalg.norm(apple - start))
    (ROOT / "out").mkdir(exist_ok=True)
    Image.fromarray(real_images()["top"]).save(ROOT / f"out/yam_{mode}{'_window' if window else ''}.png")
    print(f"RESULT mode={mode} apple_moved={moved:.3f}m apple_to_bowl_xy={dist:.3f}m "
          f"apple_z={apple[2]:.3f} bowl_z={bowl[2]:.3f} in_bowl={dist < 0.06 and apple[2] < bowl[2] + 0.08}")
    env.close()
