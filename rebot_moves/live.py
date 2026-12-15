"""실시간으로 제스처를 끼워 넣는다. 부르면 바로 돌아오고, 다음 것을 부르면 하던 동작에서 끊김 없이 이어진다.

    live = Live(Robot("http://127.0.0.1:8001"))
    live.gesture("ack")      바로 돌아온다. 팔은 뒤에서 끄덕인다
    live.gesture("think")    끄덕이던 자세에서 부드럽게 넘어가고, 다음 것이 올 때까지 되풀이한다
    live.finish()            하던 제스처를 접고 초기 자세에 선다(보통 1초 안팎). 이제 다른 코드가 팔을 써도 된다
    live.stop()              무엇보다 먼저. 그 자리에 멈춘다. 다시 움직이려면 home() 을 불러야 한다
"""
import os
import threading
import time

REAL_SKIP = set(filter(None, os.environ.get("REBOT_SKIP", "").split(",")))  # 실물에서 뺄 제스처
REAL_SOFT = set(filter(None, os.environ.get("REBOT_SOFT", "").split(",")))  # 실물에서 더 작고 느리게 할 제스처. 팔 끝에 단 폰이 흔들리지 않게

from rebot import REAL_PACE, REAL_SIZE, TICK, Robot, RobotError, move_body, ratio

LOOP_MAX = 30.0  # 초. think 같은 되풀이 동작도 이만큼이면 스스로 끝낸다
HOLDING = 10.0   # 도. 집게가 명령보다 이만큼 덜 닫혔으면 무언가를 쥔 것이다


class Live:
    def __init__(self, robot=None, real_minutes=0):
        """real_minutes: 실물일 때 사람이 주변을 확인했고 이만큼의 시간 동안 허락한다는 뜻. 0 이면 실물은 움직이지 않는다."""
        self.robot = robot or Robot()
        self.robot.moves["_home"] = {"meaning": "초기 자세로", "steps": [{"t": 0.7, "q": [0] * 6, "grip": 0}]}
        self.minutes, self.until = real_minutes, time.monotonic() + 60 * real_minutes
        self.lock, self.wake = threading.RLock(), threading.Condition()
        self.job = None            # (이름, 계획, 되풀이 끝나는 시각)
        self.now = self.speed = None  # 마지막으로 보낸 자세와 속도
        self.stopped, self.playing, self.problem = False, None, ""
        threading.Thread(target=self._work, daemon=True).start()

    # ---- 부르는 쪽
    def gesture(self, name):
        if name not in self.robot.moves or name.startswith("_"):
            raise RobotError(f"'{name}' 은 없습니다. 있는 제스처: {', '.join(self.names())}")
        return self._start(name)

    def names(self):
        return [n for n in self.robot.moves if not n.startswith("_")]

    def finish(self, timeout=5.0):
        """하던 제스처를 접고 초기 자세에 선 뒤 돌아온다. 하던 것이 없으면 바로 돌아온다."""
        with self.lock:
            if not self.playing:
                return
            self._start("_home")
        end = time.monotonic() + timeout
        while self.playing and time.monotonic() < end:
            time.sleep(0.02)
        if self.playing:
            raise RobotError("제스처가 제때 끝나지 않았습니다")

    def close(self, timeout=12.0):
        """하던 제스처가 끝나기를 기다린다. 되풀이 동작이면 접는다."""
        with self.lock:
            if self.job and self.job[2]:
                self._start("_home")
        end = time.monotonic() + timeout
        while self.playing and time.monotonic() < end:
            time.sleep(0.05)

    def leave(self):
        """프로그램이 곧 꺼질 때. 하던 제스처를 놓고, 초기 자세로 돌아가는 일은 대시보드에 맡긴다(우리가 없어도 끝까지 간다)."""
        with self.lock:
            if self.playing and not self.stopped:
                self.stopped = True
                self.job = None
                self._go_home(30)

    def stop(self):
        self.stopped = self.robot.halt = True  # 보내는 쪽이 이것부터 본다
        try:
            self.robot.hold()  # 기다리지 않고 먼저 세운다
        finally:
            with self.lock:  # 그 사이에 나간 명령이 있었을 수 있으니 한 번 더
                self.job = self.playing = None
                self.robot.hold()

    def home(self, timeout=20.0):
        """초기 자세로 돌아간다. 정지 뒤에 다시 시작하는 방법이기도 하다."""
        with self.lock:
            self._allowed(self.robot.state())
            self.job = self.playing = None
            before = self.robot.state()["speed"]
            self.stopped = self.robot.halt = False
            self._go_home(40)
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            time.sleep(0.1)
            s = self.robot.state()
            if self.stopped:
                raise RobotError("정지했습니다")
            if not s["moving"]:
                self.robot._call("/api/speed", {"speed": before})
                return
        raise RobotError("초기 자세에 제때 도착하지 못했습니다. " + s["message"])

    # ---- 안쪽
    def _go_home(self, speed):
        """대시보드에 대기 자세를 목표로 맡긴다. 대시보드의 초기 자세 버튼은 집게까지 닫아서 쓰지 않는다."""
        self.robot._call("/api/move", {"targets": {str(i): v for i, v in enumerate(self.robot.initial())}, "speed": speed})

    def off(self):
        """하던 제스처를 접고, 접은 자세로 돌아가 확인한 뒤 토크를 끈다. 다시 켜는 일은 사람이 ready 로 한다."""
        if self.stopped:
            raise RobotError("정지한 상태입니다. 사람이 괜찮다고 하면 home 으로 대기 자세에 둔 뒤 끄세요")
        self.finish()
        with self.lock:
            s = self.robot.state()
            g = s["joints"][6]
            if g["pos"] - g["target"] > HOLDING:
                raise RobotError("집게가 물건을 쥐고 있어 접지 않습니다. 먼저 내려놓으세요")
            if s["status"] == "enabled":
                self._allowed(s)
            return self.robot.off()

    def _allowed(self, s):
        if s["mode"] != "sim" and time.monotonic() > self.until:
            raise RobotError("실물 로봇을 움직일 허락이 없거나 시간이 지났습니다. 사람이 주변을 확인하고 다시 켜야 합니다")

    def _start(self, name):
        with self.lock:
            if self.stopped:
                raise RobotError("정지한 상태입니다. 사람이 다시 하라고 하면 home 을 먼저 부르세요")
            s, home = self.robot.state(), self.robot.initial()
            self._allowed(s)
            if s["mode"] != "sim" and name in REAL_SKIP:
                raise RobotError(f"{name} 은 지금 실물에서 하지 않기로 했습니다(REBOT_SKIP)")
            g = s["joints"][6]
            if g["pos"] - g["target"] > HOLDING and not self.robot.moves[name].get("holding"):
                raise RobotError("집게가 물건을 쥐고 있어 제스처를 하지 않습니다. 먼저 내려놓으세요")
            if not self.playing:
                for _ in range(20):  # 앞 동작의 명령은 끝났는데 팔이 막 멎는 중이면 잠깐 기다린다
                    if self.stopped or any(abs(j["target"] - h) > 0.5 for j, h in zip(s["joints"], home)) or not (
                            s["moving"] or any(abs(j["pos"] - h) > 6 for j, h in zip(s["joints"], home))):
                        break
                    time.sleep(0.1)
                    s = self.robot.state()
                if self.stopped:
                    raise RobotError("정지했습니다")
                self.robot._ready(s, home)  # 초기 자세가 아니면 거절
            real = s["mode"] != "sim"
            size, pace = (REAL_SIZE, REAL_PACE) if real else (1.0, 1.0)
            if real and name in REAL_SOFT:
                size, pace = size * 0.6, pace * 0.8
            start, speed = (self.now, self.speed) if self.playing else (None, None)
            plan = self.robot._plan(name, s, home, size, pace, not real, start, speed)
            loop = time.monotonic() + LOOP_MAX if self.robot.moves[name].get("loop") else 0
            with self.wake:
                self.job, self.playing = (name, plan, loop), name
                self.wake.notify()
            return {"started": name, "seconds": round(len(plan) * TICK, 1), "loop": bool(loop)}

    def _work(self):
        while True:
            with self.wake:
                while self.job is None:
                    self.wake.wait()
            try:
                self._play()
                self.problem = ""
            except RobotError as e:
                self.problem = str(e)
            with self.lock:
                self.job = self.playing = None

    def _play(self):
        s = self.robot.state()
        before, sent = s["speed"], [j["target"] for j in s["joints"]]
        job, k, tick = None, 0, time.monotonic()
        try:
            while True:
                with self.lock:
                    if self.stopped or self.job is None:
                        return
                    if self.job is not job:  # 새 동작이 들어왔다. 계획은 지금 자세와 속도에서 이어지게 만들어져 있다
                        job, k = self.job, 0
                    name, plan, loop = job
                    if k == len(plan):
                        if not loop:
                            return
                        s, home = self.robot.state(), self.robot.initial()
                        nxt = name if time.monotonic() < loop else "_home"
                        self._allowed(s)  # 되풀이하는 동안 허락한 시간이 지났을 수 있다
                        real = s["mode"] != "sim"
                        size, pace = (REAL_SIZE, REAL_PACE) if real else (1.0, 1.0)
                        job = self.job = (nxt, self.robot._plan(nxt, s, home, size, pace, not real, self.now), loop if nxt == name else 0)
                        k, plan = 0, job[1]
                    s = self.robot._watch(sent)
                    q = [round(v, 3) for v in plan[k]]
                    v = [(a - b) / TICK for a, b in zip(q, sent)]
                    moved = [i for i in range(7) if i < 6 or abs(v[i]) > 1e-3]
                    self.robot._call("/api/move", move_body({str(i): q[i] for i in moved}, v, ratio(s["joints"])))
                    sent = q
                    self.now, self.speed, k = q, v, k + 1
                tick = max(tick + TICK, time.monotonic() - TICK)
                time.sleep(max(0.0, tick - time.monotonic()))
        finally:
            try:
                self.robot._call("/api/speed", {"speed": before})
            except RobotError:
                pass
