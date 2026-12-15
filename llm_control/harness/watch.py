"""막힘 감지: 관절이 무언가에 걸리면 더 밀지 않게 한다.

기준은 inspect-robots-b601(MIT, robocurve)의 HOLD_REACH 0.09 rad 를 따랐다. 그쪽은 명령이 실측보다 0.09 rad 넘게
앞서지 못하게 막는다. 여기서는 빨리 움직일 때 생기는 정상적인 뒤처짐(kd * 속도 / kp)을 뺀 나머지로 잰다.
"""
import numpy as np

REACH = 0.09     # rad. 관절이 이만큼의 힘(kp * 0.09)으로 밀고 있으면
SHORT = 0.008    # m. 다 움직이고 멈췄는데 손끝이 이만큼 못 갔으면 약하게 얹힌 것이다(무게 보정 뒤 남는 처짐은 약 2mm)
PATIENCE = 0.15  # 초. 이만큼 이어지면 막힌 것으로 본다


class Blocked(RuntimeError):
    def __init__(self, joint, direction, push):
        self.joint, self.direction, self.push = joint, direction, push
        super().__init__(f"J{joint} 이 {'+' if direction > 0 else '-'} 방향으로 막혔습니다(모터가 {push:.1f}Nm 로 밀던 중)")


class PushWatch:
    def __init__(self, kp, kd):
        self.kp, self.kd, self.t = np.asarray(kp, float), np.asarray(kd, float), np.zeros(6)

    def check(self, cmd, q, dq, dt):
        push = self.kp * (np.asarray(cmd) - q) - self.kd * dq
        self.t = np.where(np.abs(push) > self.kp * REACH, self.t + dt, 0.0)
        j = int(np.argmax(self.t))
        if self.t[j] >= PATIENCE:
            self.t[:] = 0
            raise Blocked(j + 1, np.sign(push[j]), abs(push[j]))

    def arrived(self, cmd, q, short):
        """이동이 끝난 뒤 부른다. short: 손끝이 목표와 떨어진 거리(m)."""
        if short > SHORT:
            push = self.kp * (np.asarray(cmd) - q)
            j = int(np.argmax(np.abs(push)))
            raise Blocked(j + 1, np.sign(push[j]), abs(push[j]))
