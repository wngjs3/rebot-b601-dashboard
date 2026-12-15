"""이디스의 진행자. 기분 하나를 받아 얼굴(아이폰), 목소리, 팔을 함께 움직인다. 설치할 것 없음(파이썬 3.9 이상, 맥).

켜기:    python3 edith/edith.py                                     팔은 시뮬레이션(8001)
         python3 edith/edith.py --robot http://127.0.0.1:8000 --real-minutes 30    실물. 사람이 주변을 확인했을 때만
얼굴:    같은 와이파이의 아이폰 사파리에서 켤 때 나오는 주소를 연다
조종판:  http://127.0.0.1:8090/control   (이 컴퓨터에서만)
부르기:  curl -X POST http://127.0.0.1:8090/act -d '{"mood":"yay","say":"오케이, 접수!"}'
         curl -X POST http://127.0.0.1:8090/stop   (/home 은 대기 자세로, /off 는 접고 끄기)
AI 에이전트: edith_mcp.py 를 붙인다

같은 와이파이의 다른 기기에는 얼굴만 보인다. 움직이게 하는 주소는 이 컴퓨터에서만 받는다.
"""
import argparse
import array
import json
import math
import queue
import random
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "rebot_moves"))
from cup_auto import Cup  # noqa: E402
from live import Live  # noqa: E402
from mcp_server import situation  # noqa: E402
from rebot import REAL_SIZE, Robot, RobotError  # noqa: E402

STEP = 0.03          # 초. 입 모양을 바꾸는 간격
RATE = 22050
WATCH_MORE = 4  # 초. 반응이 끝난 뒤에도 잠깐 더 쳐다본다
THINK_MAX, LISTEN_MAX = 40, 15  # 초. 답이 안 오면 이만큼만 기다리고 평소로 돌아간다
TURN = 28.0  # 도. 얼굴이 사진 끝에 있을 때 고개를 돌리는 만큼
ARM_AFTER = 0.12     # 초. 얼굴이 먼저, 팔은 조금 뒤에

# 할 일이 없을 때 팔이 혼자 하는 작은 몸짓. 대기 자세에서 벗어나는 각도이고 늘 대기 자세로 돌아온다
IDLE = {"idle_breath": [(1.6, [0, 3, 4, 7, 0, 0]), (1.6, [0] * 6), (1.6, [0, 3, 4, 7, 0, 0]), (1.6, [0] * 6)],
        "idle_look": [(1.0, [10, 0, 0, 4, -10, 0]), (0.7, [10, 0, 0, 4, -10, 0]), (1.5, [-10, 0, 0, 4, 10, 0]), (0.7, [-10, 0, 0, 4, 10, 0]), (1.0, [0] * 6)],
        "idle_tilt": [(0.9, [0, 3, 4, 9, 0, 16]), (0.9, [0, 3, 4, 9, 0, 16]), (1.1, [0] * 6)],
        "idle_sway": [(0.9, [5, 0, 0, 0, -5, 9]), (1.2, [-5, 0, 0, 0, 5, -9]), (1.2, [5, 0, 0, 0, -5, 9]), (1.0, [0] * 6)]}

# --look-around: 고개를 들고 크게 두리번거린다. 각도는 크기(REBOT_SIZE)와 상관없이 그대로다. (초, 돌리기, 들기, 갸웃)
LOOK = {"look_a": [(1.0, 0, 32, 0), (0.8, 30, 34, 6), (0.7, 30, 34, 6), (1.3, -30, 34, -6), (0.7, -30, 34, -6), (0.7, -14, 46, 0), (0.5, -14, 46, 0), (0.8, 12, 30, 14), (0.6, 12, 30, 14), (1.0, 0, 0, 0)],
        "look_b": [(1.0, -20, 30, 0), (0.6, -20, 30, -12), (0.5, -32, 38, -4), (0.6, -32, 38, -4), (1.4, 32, 38, 4), (0.5, 32, 38, 4), (0.5, 22, 22, 12), (0.6, 22, 22, 12), (0.8, 0, 44, 0), (0.5, 0, 44, 0), (1.0, 0, 0, 0)]}


class Edith:
    def __init__(self, robot_url, real_minutes, voice, speaker):
        self.moods = json.loads((HERE / "moods.json").read_text(encoding="utf-8"))["moods"]
        self.inner = json.loads((HERE / "moods.json").read_text(encoding="utf-8")).get("inner", {})  # 진행자만 쓰는 표정
        self.watch, self.gaze = 0.0, None  # 언제까지 사람을 쳐다볼지, 지금 보는 쪽
        self.stage, self.phase, self.since, self.next, self.last = threading.RLock(), "idle", 0.0, time.monotonic() + 5, ""
        self.live = Live(Robot(robot_url), real_minutes)
        self.live.robot.moves.update({k: {"meaning": "", "steps": [{"t": t, "q": q} for t, q in v]} for k, v in IDLE.items()})
        self.live.robot.moves.update({k: {"meaning": "", "steps": [{"t": t, "q": [0] * 6, "base": [y * 0.6, 0, 0, u, -y * 0.4, k2]} for t, y, u, k2 in v]} for k, v in LOOK.items()})
        self.idle_arm, self.fidget, self.tracker, self.habits, self.pause = True, "", None, list(IDLE), (4, 7)
        self.voice, self.speaker, self.player = voice, speaker, None
        self.sound, self.until = threading.Lock(), 0.0  # 소리는 한 번에 하나, 표정을 언제까지 둘지
        self.faces, self.lock, self.turn = set(), threading.Lock(), 0
        self.dir, self.arm = Path(tempfile.mkdtemp(prefix="edith-")), "아직 안 움직임"
        self.said, self.voice_lock = {}, threading.Lock()
        threading.Thread(target=self._warm_up, daemon=True).start()
        threading.Thread(target=self._alive, daemon=True).start()
        self.picking = False  # 컵을 집는 동안 팔은 다른 몸짓을 하지 않는다
        self.looked = self.met = 0.0  # 카메라 쪽이 마지막으로 알려 온 때, 사람 얼굴이 마지막으로 보인 때
        self.seen = {}  # 얼굴을 띄운 기기가 알려 온 값

    def send(self, event, data):
        msg = f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()
        with self.lock:
            for q in self.faces:
                q.put(msg)

    def act(self, mood, say=None, move=True):
        """바로 돌아온다. say 를 안 주면 기분에 적힌 말을 하고, 빈 글이면 말하지 않는다."""
        if mood not in self.moods:
            raise ValueError(f"'{mood}' 기분은 없습니다. 있는 기분: {', '.join(self.moods)}")
        m = self.moods[mood]
        say = m.get("say", "") if say is None else say
        name = m.get("move")
        if name:  # 팔이 꺼져 있어도 얼굴은 같은 박자로 움직인다
            sec, track = self._beat(name)
            hold = m.get("hold", sec)
        else:
            sec, track, hold = 0, None, m.get("hold", 0 if mood in ("calm", "sleep") else 4)
        with self.stage:
            turn = self._enter("react" if hold else "sleep" if mood == "sleep" else "idle")
            self.until = time.monotonic() + hold
            self.send("feel", {"mood": mood})
        if name:
            self.send("move", {"mood": mood, "seconds": sec, "track": track, "loop": bool(m.get("loop"))})
        threading.Thread(target=self._talk, args=(turn, say.strip()[:300], hold, mood), daemon=True).start()
        if not (move and name):
            threading.Thread(target=self._rest, daemon=True).start()
        else:
            threading.Thread(target=self._arm, args=(turn, name, mood, bool(m.get("loop")), track), daemon=True).start()
        return {"mood": mood, "say": say, "move": m.get("move")}

    def _enter(self, phase):
        """새 순간으로 넘어간다. 앞 순간의 말, 소리, 예약은 모두 무효가 된다."""
        with self.stage:
            self.turn += 1
            self.phase, self.since, self.next = phase, time.monotonic(), time.monotonic() + random.uniform(4, 8)
            self._hush()
            return self.turn

    def hear(self, phase, level=0.0, move=False):
        """아스트라를 기다리지 않는 반응. 부르는 쪽이 순간만 알려 주면 얼굴과 소리가 이어진다."""
        if phase == "level":
            if self.phase == "idle":  # 사람이 말하는 동안에는 혼잣말을 미룬다. 마이크에 섞이면 받아쓰기가 틀린다
                self.next = max(self.next, time.monotonic() + 4)
            if self.phase != "think":
                self.send("level", {"v": max(0.0, min(1.0, float(level)))})
            return self.phase
        if phase not in ("listen", "think", "idle"):
            raise ValueError("phase 는 listen, level, think, idle 중 하나입니다")
        with self.stage:
            if phase == "idle":  # 아스트라가 이미 반응하고 있으면 끊지 않는다
                if self.phase in ("listen", "think"):
                    self._enter("idle")
                    self.send("feel", {"mood": "calm"})
                return self.phase
            turn = self._enter(phase)
            self.next = self.since + 1.0
            self._show(turn, "hear" if phase == "listen" else "got", "hear" if phase == "listen" else "got")
        if phase == "listen" and move and time.monotonic() - self.met < 1.5:  # 얼굴이 보이면 그쪽으로 고개를 들고 따라간다
            threading.Thread(target=self._track, daemon=True).start()
        elif phase == "listen" and move:
            threading.Thread(target=self._arm, args=(turn, "curious", "hear", False, self._beat("curious")[1]), daemon=True).start()
        elif phase == "listen" or self.live.playing == "think":  # 듣는 동작은 끊지 않고 마저 하게 둔다
            threading.Thread(target=self._rest, daemon=True).start()
        return self.phase

    def alone(self):
        """카메라가 보고 있는데 사람 얼굴이 안 보인다. 카메라 쪽이 꺼져 있으면 알 수 없으니 아니라고 한다."""
        now = time.monotonic()
        return now - self.looked < 2 and now - self.met > 2.5

    def look(self, x, y=0.0):
        """카메라가 알려 준 사람 쪽. 부른 뒤부터 반응이 끝나고 조금 더까지만 쳐다본다."""
        self.looked = time.monotonic()
        if x is not None:
            self.met = self.looked
        watch = self.phase in ("listen", "think", "react") or self.phase == "idle" and time.monotonic() < self.watch
        if self.phase in ("listen", "think", "react"):
            self.watch = time.monotonic() + WATCH_MORE
        now = [max(-1.2, min(1.2, float(x))), max(-1.0, min(1.0, float(y)))] if watch and x is not None else None
        if now or self.gaze:
            self.send("look", {"at": now})
        self.gaze = now
        return watch

    def _show(self, turn, mood, sound=""):
        with self.stage:
            if turn != self.turn:
                return
            self.send("feel", {"mood": mood})
            if sound:
                threading.Thread(target=self._talk, args=(turn, "", 0, sound), daemon=True).start()

    def _tune(self, kind):
        """같은 소리가 잇따르지 않게 번갈아 낸다."""
        self.tunes = [t for t in getattr(self, "tunes", []) if t.startswith(kind)] or random.sample([f"{kind}{i}" for i in range(1, 5)], 4)
        return self.tunes.pop()

    def _pick(self, kind):
        self.last = random.choice([k for k in self.inner if k.startswith(kind) and k != self.last])
        return self.last

    def _alive(self):
        """할 일이 없거나 아스트라를 기다리는 동안에도 얼굴과 소리를 살려 둔다. 평소에는 팔도 작게 움직인다."""
        back = 0.0
        while True:
            time.sleep(0.05)
            now = time.monotonic()
            with self.stage:
                if now < self.next:
                    if self.phase != "idle":
                        back = 0.0
                    elif back and now >= back:
                        back = 0.0
                        self._show(self.turn, "calm")
                    continue
                if self.phase == "think":
                    if now - self.since > THINK_MAX:
                        self._enter("idle")
                        self.send("feel", {"mood": "calm"})
                    else:
                        self._show(self.turn, self._pick("muse"), self._tune("hum"))
                        self.next = now + random.uniform(1.8, 2.8)
                elif self.phase == "listen":
                    self.next = now + 1
                    if now - self.since > LISTEN_MAX:
                        self._enter("idle")
                        self.send("feel", {"mood": "calm"})
                elif self.phase == "idle":
                    self._show(self.turn, self._pick("peek"), self._tune("peep"))
                    back, self.next = now + 2.4, now + random.uniform(*self.pause)
                    if self.idle_arm and not self.picking and not self.live.playing and not self.live.stopped:
                        threading.Thread(target=self._fidget, args=(self.turn, self.last), daemon=True).start()
                else:
                    self.next = now + 1

    def _fidget(self, turn, mood):
        name = self.fidget = random.choice([k for k in self.habits if k != self.fidget])
        try:
            if turn == self.turn and not self.picking:
                t = self.live.gesture(name)["seconds"]
                self.send("move", {"mood": mood, "seconds": t, "track": self._beat(name)[1], "loop": False})
        except RobotError:
            pass  # 팔이 꺼졌거나 허락이 없으면 얼굴만 살아 있는다

    def _track(self):
        """듣고 생각하는 동안 팔이 얼굴 쪽으로 고개를 들고 따라간다. 앞으로 내밀지 않고 돌리고 들기만 한다."""
        me = self.tracker = object()
        aim, sent, at = None, None, 0.0
        try:
            size = REAL_SIZE if self.live.robot.state()["mode"] != "sim" else 1.0
            while True:
                with self.stage:
                    if me is not self.tracker or self.phase not in ("listen", "think") or self.picking or self.live.stopped:
                        break
                    if self.gaze or aim is None:
                        x, y = self.gaze or (0.0, 0.0)
                        want = (max(-TURN, min(TURN, x * TURN)), max(14.0, min(38.0, 28.0 - 14.0 * y)))
                        aim = want if aim is None else tuple(a + (w - a) * 0.5 for a, w in zip(aim, want))  # 튀는 값에 홱 돌지 않게
                    now = time.monotonic()
                    if sent is None or now - at > 2.0 or max(abs(a - b) for a, b in zip(aim, sent)) > 3:
                        yaw, up = aim
                        q = [v / size for v in (yaw * 0.6, 0, 0, up, -yaw * 0.4, 5)]
                        self.live.robot.moves["gaze"] = {"meaning": "", "steps": [{"t": t, "q": v} for t, v in ((0.4, q), (3.0, q), (0.9, [0] * 6))]}
                        self.live.gesture("gaze")
                        self.arm, sent, at = "gaze", aim, now
                time.sleep(0.2)
            if me is self.tracker and self.phase in ("idle", "react") and self.live.playing == "gaze":
                self.live.finish()
        except RobotError as e:
            self.arm = f"못 함: {e}"
            print("팔:", e, flush=True)

    def _settle(self, sec=12):
        """혼자 하던 몸짓을 접고 팔이 멎기를 기다린다."""
        self.live.finish()
        end = time.monotonic() + sec
        while time.monotonic() < end and not self.live.stopped and (self.live.playing or self.live.robot.state()["moving"]):
            time.sleep(0.05)

    def _hush(self):
        """하던 말을 멈춘다."""
        with self.sound:
            if self.player and self.player.poll() is None:
                self.player.terminate()
            self.player = None
        self.send("hush", {})

    def _rest(self):
        """팔을 안 쓰는 기분이면 하던 제스처를 접는다."""
        try:
            self.live.finish()
        except RobotError as e:
            print("팔:", e, flush=True)

    def _beat(self, name):
        """제스처의 길이와, 고개 좌우, 위아래, 기울기, 집게가 때마다 얼마나 움직이는지. 얼굴이 이것을 따라간다."""
        steps = self.live.robot.moves[name]["steps"]
        total, t, grip, track = sum(s["t"] for s in steps), 0.0, 0.0, []
        for s in steps:
            t, q, grip = t + s["t"], [a + b for a, b in zip(s["q"], s.get("base", [0] * 6))], s.get("grip", grip)
            track.append([round(t / total, 3), round((q[0] - q[4]) / 48, 2), round(-q[3] / 60, 2), round(q[5] * 0.6, 1), grip])
        return round(total, 2), track

    def _arm(self, turn, name, mood, loop, track):
        time.sleep(ARM_AFTER)
        if turn != self.turn or self.picking:
            return
        try:
            for _ in range(60):  # 앞 동작이 막 멎는 중이면 잠깐 기다린다
                if self.live.playing or self.live.stopped or not self.live.robot.state()["moving"]:
                    break
                time.sleep(0.05)
            if turn != self.turn:
                return
            r = self.live.gesture(name)
            self.arm = name
            if not loop and turn == self.turn:
                self.until = time.monotonic() + r["seconds"]  # 실물은 조금 더 걸린다
            self.send("move", {"mood": mood, "seconds": r["seconds"], "track": track, "loop": loop})  # 실제 빠르기에 맞춘다
        except RobotError as e:  # 팔이 안 돼도 얼굴과 말은 이어진다
            self.arm = f"못 함: {e}"
            print("팔:", e, flush=True)

    def _talk(self, turn, say, hold, mood=""):
        sec = 0.0
        if say or (HERE / f"sfx/{mood}.wav").exists():
            try:
                wav, env, sec = self._voice(say, mood)
            except (OSError, subprocess.SubprocessError, wave.Error) as e:
                print("목소리:", e, flush=True)
            else:
                if turn != self.turn:
                    return
                phone = self.speaker == "phone"
                self.send("speak", {"url": f"audio/{wav.name}" if phone else None, "env": env, "step": STEP})
                if not phone:
                    with self.sound:
                        if turn == self.turn:
                            self.player = subprocess.Popen(["afplay", str(wav)])
        if hold:
            time.sleep(sec + 0.6)
            while turn == self.turn and time.monotonic() < self.until:
                time.sleep(0.05)
            if turn == self.turn:
                with self.stage:
                    if turn == self.turn:  # 여운을 남기고 평소 얼굴로
                        self.phase, self.next = "idle", time.monotonic() + random.uniform(4, 8)
                        self.send("feel", {"mood": "glow"})
                if self.live.playing == "think":
                    self.live.finish()

    def _voice(self, say, mood=""):
        """효과음을 앞세우고 글을 소리로 이어 붙인다. 한 번 만든 소리는 다시 만들지 않는다."""
        with self.voice_lock:
            if self.voice == "beep":  # 말 대신 기계 소리만 낸다
                fx = HERE / f"sfx/{mood if (HERE / f'sfx/{mood}.wav').exists() else 'ack'}.wav"
                wav = self.dir / fx.name
                wav.write_bytes(fx.read_bytes())
                return (wav, *self._loudness(wav))
            if (mood, say) not in self.said:
                n, env, sec, voice = len(self.said) + 1, [], 0.0, array.array("h")
                if say:
                    raw = self.dir / f"say{n}.wav"
                    subprocess.run(["say", "-v", self.voice, "-o", str(raw), f"--data-format=LEI16@{RATE}", "--", say], check=True, timeout=15)
                    env, sec = self._loudness(raw)
                    voice = self._read(raw)
                fx = HERE / f"sfx/{mood}.wav"
                fx = self._read(fx) if fx.exists() else array.array("h")
                late = round(min(len(fx) / RATE, 0.6) / STEP) if fx else 0  # 긴 효과음은 말 밑에 깔린다
                gap = int(late * STEP * RATE)
                out = array.array("h", bytes(2 * max(len(fx), gap + len(voice))))
                for k, v in enumerate(fx):
                    out[k] = int(v * (0.75 if k < gap or not voice else 0.3))
                for k, v in enumerate(voice, gap):
                    out[k] = max(-32767, min(32767, out[k] + v))
                wav = self.dir / f"{n}.wav"
                with wave.open(str(wav), "wb") as w:
                    w.setnchannels(1), w.setsampwidth(2), w.setframerate(RATE)
                    w.writeframes(out.tobytes())
                self.said[(mood, say)] = (wav, [0] * late + env, len(out) / RATE)  # 입은 말할 때만 벌린다
            return self.said[(mood, say)]

    @staticmethod
    def _read(path):
        with wave.open(str(path)) as w:
            return array.array("h", w.readframes(w.getnframes()))

    def _warm_up(self):
        for k, m in self.moods.items():
            if m.get("say"):
                self._voice(m["say"], k)

    @staticmethod
    def _loudness(path):
        with wave.open(str(path)) as w:
            rate, data = w.getframerate(), array.array("h", w.readframes(w.getnframes()))
        n = int(rate * STEP)
        loud = [math.sqrt(sum(v * v for v in data[i:i + n:4]) / max(1, len(data[i:i + n:4]))) for i in range(0, len(data), n)]
        top = max(loud or [1]) or 1
        return [round(min(1.0, (v / top) ** 0.7), 2) if v > top * 0.06 else 0 for v in loud], len(data) / rate

    def cup(self):
        """정해진 자리의 컵을 집어 들었다가 내려놓는다. 바로 돌아온다. 정말 들렸는지는 알 수 없어서 성공했다고 하지 않는다."""
        with self.stage:
            if self.picking:
                raise RobotError("이미 컵을 집는 중입니다")
            self.picking = True
        try:
            if self.live.stopped:
                raise RobotError("정지한 상태입니다. 사람이 다시 하라고 하면 home 을 먼저 부르세요")
            self._settle()
            robot = self.live.robot
            s = robot.state()
            self.live._allowed(s)
            hot = max(j.get("temp") or 0 for j in s["joints"])
            if hot >= 64:
                raise RobotError(f"모터가 {hot:.0f}도라 컵을 집지 않습니다. 접어서 식혀야 합니다")
            robot._ready(s, robot.initial())
        except BaseException:
            self.picking = False
            raise
        threading.Thread(target=self._cup, daemon=True).start()
        return "컵을 집으러 갑니다. 40초쯤 걸립니다"

    def _cup(self):
        robot, speed = self.live.robot, None
        faces = {"벌리고 내려가기": "ok", "집기": "listen", "들고 있기": "giggle", "놓기": "listen"}

        def tell(text):
            self.arm = f"컵: {text}"
            if text in faces and not self.live.stopped:
                self.act(faces[text], "", move=False)

        try:
            speed = robot.state()["speed"]
            c = Cup(robot, lambda: self.live.stopped)
            c.pick(tell=tell)
            c.send(robot.initial(), 20)
            self.arm = "컵 동작을 마침. 들렸는지는 사람이 본다"
            self.act("done", "", move=False)
        except RobotError as e:
            self.arm = f"컵: 멈춤. {e}"
            print("팔:", self.arm, flush=True)
            if not self.live.stopped:
                self.act("sad", "", move=False)
        finally:
            self.picking = False
            if speed and not self.live.stopped:
                try:
                    robot._call("/api/speed", {"speed": speed})
                except RobotError:
                    pass

    def off(self):
        """잘 자라고 인사하고, 팔을 접은 것을 확인한 뒤 토크를 끈다."""
        if self.picking:
            raise RobotError("컵을 집는 중입니다. 먼저 멈추거나 끝나기를 기다리세요")
        turn = self._enter("still")
        self._settle()
        self.arm = self.live.off()  # 접지 못하면 여기서 이유와 함께 끝난다. 끄지 않았는데 잘 자라고 하지 않는다
        self.phase = "sleep"
        self.send("feel", {"mood": "sleep"})
        threading.Thread(target=self._talk, args=(turn, "오늘도 즐거웠어. 잘 자!", 0, "sleep"), daemon=True).start()
        return self.arm

    def wake_up(self):
        if self.phase in ("still", "sleep"):
            self._enter("idle")
            self.send("feel", {"mood": "calm"})

    def why_still(self):
        """지금 부르면 팔이 거절할 까닭. 없으면 None."""
        if self.live.stopped:
            return "정지한 상태입니다. 사람이 다시 하라고 해야 움직입니다"
        if self.picking:
            return "컵을 집는 중입니다"
        try:
            s = self.live.robot.state()
            if s["status"] != "enabled":
                return f"팔에 힘이 들어가 있지 않습니다({s['status']}). 사람이 켜야 합니다"
            self.live._allowed(s)
        except RobotError as e:
            return str(e)

    def stop(self):
        """멈춘다. 명령이 로봇에 닿지 않았으면 RobotError 를 낸다."""
        failed = None
        self.turn += 1  # 막 시작하려던 팔과 말을 먼저 무효로 만든다
        self.phase = "still"  # 다시 하라고 할 때까지 소리도 몸짓도 없다
        try:
            self.live.stop()
            self.arm = "정지함"
        except Exception as e:
            failed = self.arm = f"정지 명령이 닿지 않음. 비상 정지를 누르세요: {e}"
        finally:
            self._hush()
            self.send("feel", {"mood": "calm"})
        if failed:
            raise RobotError(failed)
        return "정지함"


CONTROL = """<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>이디스 조종판</title>
<style>body{margin:24px auto;max-width:760px;padding:0 16px;font:16px/1.5 -apple-system,"Apple SD Gothic Neo",sans-serif;color:#111;background:#fff}
button{font:inherit;padding:14px 8px;border:1px solid #bbb;border-radius:8px;background:#fff;cursor:pointer}button:hover{background:#f2f2f2}button:active{background:#e4e4e4}button:focus-visible{outline:3px solid #0a84a0}
#g{display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:8px;margin:16px 0}#stop{width:100%;background:#c81e1e;color:#fff;border:0;font-weight:600;font-size:20px}#stop:hover{background:#a81616}
input{font:inherit;padding:12px;border:1px solid #bbb;border-radius:8px;width:100%;box-sizing:border-box}#s{color:#444;min-height:3em}iframe{width:100%;aspect-ratio:896/414;border:0;border-radius:12px;background:#000}</style>
<iframe src="/" title="얼굴 미리 보기"></iframe><p><button id="stop">멈춰 (스페이스)</button></p>
<label for="t">할 말 (비우면 기분에 맞는 말)</label><input id="t"><div id="g"></div><button id="cup">컵 집기</button> <button id="home">대기 자세로</button> <button id="off">잘 자 (접고 끄기)</button> <label><input id="arm" type="checkbox" checked style="width:auto"> 팔도 움직이기</label><p id="s" role="status"></p>
<script>const $=i=>document.getElementById(i),post=(p,b)=>fetch(p,{method:'POST',body:JSON.stringify(b||{})}).then(r=>r.json()).then(j=>$('s').textContent=j.error||j.ok||JSON.stringify(j));
const keys='1234567890qwertyuiop';fetch('status').then(r=>r.json()).then(s=>Object.entries(s.moods).filter(([k])=>k!='calm').forEach(([k,l],i)=>{const b=document.createElement('button');b.textContent=(keys[i]||'')+' '+l;b.onclick=()=>post('act',{mood:k,say:$('t').value||null,move:$('arm').checked});$('g').append(b);b.dataset.k=keys[i]}));
$('stop').onclick=()=>post('stop');$('cup').onclick=()=>post('cup');$('home').onclick=()=>post('home');$('off').onclick=()=>post('off');
addEventListener('keydown',e=>{if(e.target==$('t'))return;if(e.code=='Space'){e.preventDefault();post('stop')}else document.querySelector(`[data-k="${CSS.escape(e.key)}"]`)?.click()});
setInterval(()=>fetch('status').then(r=>r.json()).then(s=>document.title=`이디스 (얼굴 ${s.faces}) 팔: ${s.arm}`),1500)</script></html>"""


def handler(edith):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a): ...

        def here(self):  # 이 컴퓨터에서 온 요청이고, 다른 웹페이지가 시킨 것이 아닐 때만
            host = (self.headers.get("Host") or "").split(":")[0]
            origin = self.headers.get("Origin")
            return self.client_address[0] == "127.0.0.1" and host in ("127.0.0.1", "localhost") and origin in (
                None, f"http://{self.headers.get('Host')}")

        def out(self, body, kind="application/json; charset=utf-8", code=200):
            body = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/":
                return self.out((HERE / "face.html").read_bytes(), "text/html; charset=utf-8")
            if path == "/icon.png":
                return self.out((HERE / "icon.png").read_bytes(), "image/png")
            if path == "/events":
                return self.events()
            if path == "/fps":
                v = dict(p.split("=", 1) for p in self.path.partition("?")[2].split("&") if "=" in p)
                if all(v.get(k, "").isdigit() and len(v[k]) < 6 for k in ("n", "w", "h", "s")) and (len(edith.seen) < 8 or self.client_address[0] in edith.seen):
                    edith.seen[self.client_address[0]] = f"{v['w']}x{v['h']}, 초당 {v['n']}장, 소리 {'켜짐' if v['s'] == '1' else '꺼짐(화면을 눌러야 함)'}"
                return self.out({})
            if path.startswith("/audio/") and path[7:-4].isalnum() and path.endswith(".wav"):
                f = edith.dir / path[7:]
                return self.out(f.read_bytes(), "audio/wav") if f.exists() else self.out({"error": "없음"}, code=404)
            if self.here() and path == "/control":
                return self.out(CONTROL.encode(), "text/html; charset=utf-8")
            if self.here() and path == "/status":
                return self.out({"moods": {k: m["label"] for k, m in edith.moods.items()}, "faces": len(edith.faces), "seen": edith.seen, "about": situation(edith.live), "arm": edith.arm, "phase": edith.phase, "face": not edith.alone()})
            self.out({"error": "없는 주소이거나 이 컴퓨터에서만 쓸 수 있습니다"}, code=404)

        def events(self):
            q = queue.Queue()
            self.send_response(200)
            for k, v in (("Content-Type", "text/event-stream"), ("Cache-Control", "no-store"), ("Connection", "close")):
                self.send_header(k, v)
            self.end_headers()
            self.close_connection = True
            q.put(f"event: page\ndata: {int((HERE / 'face.html').stat().st_mtime)}\n\n".encode())  # 얼굴 파일이 바뀌었으면 새로 뜬다
            q.put(f"event: moods\ndata: {json.dumps({**edith.moods, **edith.inner}, ensure_ascii=False)}\n\n".encode())
            with edith.lock:
                edith.faces.add(q)
            try:
                while True:
                    try:
                        msg = q.get(timeout=10)
                    except queue.Empty:
                        msg = b": ping\n\n"
                    self.wfile.write(msg)
                    self.wfile.flush()
            except OSError:
                pass
            finally:
                with edith.lock:
                    edith.faces.discard(q)

        def do_POST(self):
            size = self.headers.get("Content-Length") or "0"
            if not size.isdigit() or int(size) > 10000:
                self.close_connection = True
                return self.out({"error": "요청이 너무 깁니다"}, code=413)
            raw = self.rfile.read(int(size))
            if not self.here():
                return self.out({"error": "이 컴퓨터에서만 시킬 수 있습니다"}, code=403)
            try:
                b = json.loads(raw or b"{}")
                if self.path == "/act":
                    r = edith.act(b["mood"], b.get("say"), b.get("move", True))  # 얼굴과 소리가 먼저다
                    return self.out({**r, "still": edith.why_still() if b.get("check") else None})  # 팔이 못 움직이는 까닭
                if self.path == "/look":
                    return self.out({"watching": edith.look(b.get("x"), b.get("y") or 0)})
                if self.path == "/phase":
                    return self.out({"phase": edith.hear(b["phase"], b.get("level", 0), b.get("move") == "always" or b.get("move", False) and not edith.alone())})
                if self.path == "/cup":
                    return self.out({"ok": edith.cup()})
                if self.path == "/stop":
                    return self.out({"ok": edith.stop()})
                if self.path == "/off":
                    return self.out({"ok": edith.off()})
                if self.path == "/home":
                    if edith.picking:
                        raise RobotError("컵을 집는 중입니다. 먼저 멈추세요")
                    try:
                        edith.live.home()
                    finally:
                        edith.wake_up()  # 팔이 없거나 못 돌아가도 얼굴은 깨운다. 팔은 정지한 채다
                    return self.out({"ok": "대기 자세입니다"})
                self.out({"error": "없는 주소입니다"}, code=404)
            except (ValueError, KeyError, TypeError, AttributeError, RobotError) as e:
                self.out({"error": str(e)}, code=400)

    return H


def lan_ip():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))  # 보내지는 않는다. 어느 주소로 나가는지만 본다
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def main():
    p = argparse.ArgumentParser(description="이디스: 얼굴, 목소리, 팔을 함께 움직인다")
    p.add_argument("--port", type=int, default=8090)
    p.add_argument("--robot", default="http://127.0.0.1:8001")
    p.add_argument("--real-minutes", type=float, default=0, help="실물: 사람이 주변을 확인했고 이 시간(분) 동안 허락한다")
    p.add_argument("--look-around", action="store_true", help="평소에 고개를 들고 크게 두리번거린다")
    p.add_argument("--still", action="store_true", help="평소에는 팔을 움직이지 않는다(얼굴과 소리만)")
    p.add_argument("--voice", default="beep", help="beep 은 기계 소리만. Yuna 처럼 맥 목소리 이름을 주면 말도 한다")
    p.add_argument("--speaker", choices=["phone", "mac"], default="phone", help="목소리를 낼 곳")
    a = p.parse_args()
    edith = Edith(a.robot, a.real_minutes, a.voice, a.speaker)
    edith.idle_arm = not a.still
    if a.look_around:
        edith.habits, edith.pause = list(LOOK), (2, 4)
    server = ThreadingHTTPServer(("0.0.0.0", a.port), handler(edith))
    server.daemon_threads = True

    def quit(*_):
        raise KeyboardInterrupt

    for s in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(s, quit)
    print(f"아이폰에서 열 주소:  http://{lan_ip()}:{a.port}\n조종판:              http://127.0.0.1:{a.port}/control\n팔: {a.robot}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            edith.live.leave()
        except RobotError as e:
            print("팔:", e)


if __name__ == "__main__":
    main()
