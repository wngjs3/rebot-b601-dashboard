"""MuJoCo 시뮬레이션 백엔드. 실물 팔 없이 하네스 루프를 연습하는 용도다.

과제 풀이 코드는 여기 두지 않는다. 관절 이동, 집게, 상태 읽기, 사진 찍기만 있다.
실물(Dream-1)에서는 backends/dream.py 가 같은 이름의 메서드를 제공한다.
"""
from pathlib import Path
import numpy as np
import mujoco

ROOT = Path(__file__).resolve().parents[2]
SCENE = ROOT / "vendor/ReBot_Arm_DigitalTwin_RS/rebotarm_ros2_RS/src/rebotarm_mujoco_rs/models/rs_grasp_scene.xml"
ARM = [f"joint{i}" for i in range(1, 7)]
KP = np.array([150.0, 150.0, 150.0, 50.0, 50.0, 50.0])
KD = np.array([10.0, 10.0, 10.0, 3.0, 3.0, 3.0])


class SimArm:
    def __init__(self, scene=SCENE, torque_noise=0.3, seed=0):
        self.m = scene if isinstance(scene, mujoco.MjModel) else mujoco.MjModel.from_xml_path(str(scene))
        self.d = mujoco.MjData(self.m)
        self.rng = np.random.default_rng(seed)
        self.torque_noise = torque_noise  # QDD 모터 토크 읽기의 노이즈 흉내(Nm, 표준편차)
        jid = [mujoco.mj_name2id(self.m, mujoco.mjtObj.mjOBJ_JOINT, n) for n in ARM + ["joint7"]]
        self.qadr = self.m.jnt_qposadr[jid]
        self.vadr = self.m.jnt_dofadr[jid]
        self.lo, self.hi = self.m.jnt_range[jid].T
        self.q_cmd = self.d.qpos[self.qadr].copy()
        self.gravity = None  # 관절각을 받아 무게를 받칠 토크 6개를 주는 함수. None 이면 시뮬레이션이 정확히 받쳐 준다
        self._renderer = None
        mujoco.mj_forward(self.m, self.d)

    # ---- 읽기
    def state(self):
        tau = self.d.qfrc_actuator[self.vadr[:6]] + self.rng.normal(0, self.torque_noise, 6)
        return {
            "t": round(float(self.d.time), 3),
            "q": self.d.qpos[self.qadr[:6]].round(4).tolist(),
            "dq": self.d.qvel[self.vadr[:6]].round(4).tolist(),
            "tau": tau.round(3).tolist(),
            "gripper": round(float(self.d.qpos[self.qadr[6]]), 4),
        }

    def body_pos(self, name):
        """시뮬레이션에서만 되는 정답 위치. 실물에는 없으니 검증은 카메라로 한다."""
        return self.d.body(name).xpos.round(4).tolist()

    # ---- 쓰기
    def _step(self):
        q, dq = self.d.qpos[self.qadr], self.d.qvel[self.vadr]
        u = np.empty(7)
        u[:6] = KP * (self.q_cmd[:6] - q[:6]) - KD * dq[:6] + (
            self.d.qfrc_bias[self.vadr[:6]] if self.gravity is None else np.asarray(self.gravity(self.q_cmd[:6])))
        u[6] = 3000.0 * (self.q_cmd[6] - q[6]) - 60.0 * dq[6]
        cr = self.m.actuator_ctrlrange[:7]
        self.d.ctrl[:7] = np.clip(u, cr[:, 0], cr[:, 1])
        mujoco.mj_step(self.m, self.d)

    def hold(self, duration=0.5):
        for _ in range(int(duration / self.m.opt.timestep)):
            self._step()
        return self.state()

    def move_joints(self, q, duration=2.0):
        """관절 6개 목표 각도(rad)로 부드럽게 이동. 범위를 넘으면 ValueError."""
        q = np.asarray(q, float)
        if q.shape != (6,) or np.any(q < self.lo[:6]) or np.any(q > self.hi[:6]):
            raise ValueError(f"joint target out of range: {q.tolist()} (lo {self.lo[:6].tolist()}, hi {self.hi[:6].tolist()})")
        q0, n = self.q_cmd[:6].copy(), max(1, int(duration / self.m.opt.timestep))
        for i in range(n):
            s = (i + 1) / n
            self.q_cmd[:6] = q0 + (q - q0) * (3 * s**2 - 2 * s**3)
            self._step()
        return self.hold(0.3)

    def gripper(self, opening, duration=0.8):
        """집게 벌림(m). 0 은 닫힘, 최대 0.05."""
        self.q_cmd[6] = float(np.clip(opening, self.lo[6], self.hi[6]))
        return self.hold(duration)

    def snap(self, path, camera="overhead_rgb", size=(480, 640)):
        from PIL import Image
        if self._renderer is None:
            self._renderer = mujoco.Renderer(self.m, *size)
        self._renderer.update_scene(self.d, camera=camera)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(self._renderer.render()).save(path)
        return str(path)

    def close(self):
        """그리기 장치를 닫는다. 한 프로세스에서 SimArm 을 여러 번 만들 때 안 닫으면 사진이 가끔 뒤집히고 색이 바뀐다."""
        if self._renderer is not None:
            self._renderer.close()
            self._renderer = None
