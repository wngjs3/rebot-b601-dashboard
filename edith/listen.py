"""더미에게 목소리로 말 걸기. 먼저 진행자(edith.py)를 켜 둔다.

켜기:  ./edith/listen.sh
말:    "헤이 더미, 춤춰 줘" 처럼 부르고 말한다. "헤이 더미"만 부르면 듣는 얼굴이 되고 8초 안에 이어서 말하면 된다.
       "멈춰"는 부르지 않아도 듣는다
키:    s  바로 정지      h  대기 자세로 돌아가 다시 시작      q  끝내기      스페이스  부르지 않고 바로 말하기

마이크 -> 맥 안에서 받아쓰기(faster-whisper) -> 두뇌(계속 켜 둠) -> edith 도구
두뇌는 아스트라(codex app-server)가 기본이고, --brain claude 를 주면 클로드(claude)다.
부르지 않은 말은 맥 안에서 버리고 아스트라에 보내지 않는다.
"멈춰"는 아스트라를 기다리지 않고 바로 정지로 보낸다. 실물 팔에서는 그래도 비상 정지를 누를 사람이 있어야 한다.
"""
import argparse
import json
import os
import queue
import re
import select
import subprocess
import sys
import tempfile
import termios
import threading
import time
import tty
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
STOP = re.compile(r"멈춰|멈처|멈추|멈줘|그만|정지|스톱|스탑|stop", re.I)
RATE = 16000
# 받아쓰기가 "더미"를 조금씩 다르게 적는다. "헤이"를 같이 불렀거나 말이 이름으로 시작할 때만 부른 것으로 본다
NAME = r"(?:더\s?미|덤\s?이|더\s?비|덤\s?미|도\s?미|떠\s?미|dum+[iy]e?|dummy)"
WAKE = re.compile(rf"(?:(?:안녕|안뇽|헤이|해이|히이|히|헤에|헤|에이|헤\s?이|hey|hei|hi|하이)[\s,.!]*{NAME}|^\W*{NAME}|^\W*(?:헤이|해이|히이|히|헤)\s?[퍼터토텀]\s?[미이])(?:야|아|이)?(?=$|[\s,.!?~])[\s,.!?~]*", re.I)
# 이름만 짧게 부르면 더 심하게 틀리게 적힌다("히퍼미"). 말 전체가 이 모양일 때만 너그럽게 본다
HEY = r"(?:헤이|해이|히이|헤에|에이|제이|페이|하이|저의|해의|회의|에의|이|히|헤|해|hey|hi)"
LOOSE = re.compile(r"^\W*(?:헤이|해이|히이|헤에|에이|제이|페이|하이|히|헤|해)[\s,.!]*[더퍼터토텀덤떠또]\s?[미이](?:야|아)?[\s,.!?~]+(?=\S)", re.I)  # "히퍼미, 춤춰 줘"
ALONE = re.compile(rf"^\W*{HEY}[\s,.!]*(?:도움이|더 ?[미이니비민믿밑]|[더퍼터토텀덤떠도동또]\s?[미이니비며]|텀|덤)(?:야|아)?\W*$|^\W*{NAME}(?:야|아)?\W*$|^\W*hey,? \w{{3,6}}\W*$", re.I)
# 소음을 받아쓰면 나오는 헛말. 부른 뒤에 이것이 오면 명령으로 치지 않고 계속 기다린다
NOISE = re.compile(r"^\W*(?:(?:이 영상은|이곳은|이 시원한|시청해 ?주셔서|구독|감사합니다|이|아|어|음|자|오)[\s,.!?]*)+$")
FOLLOW = 9.0   # 초. 이름만 부른 뒤 이어지는 말을 기다리는 시간
QUIET = 0.4    # 초. 이만큼 조용하면 말이 끝난 것으로 본다
CHAT = 8.0     # 초. 한 번 부른 뒤 이만큼은 이름을 다시 부르지 않아도 이어서 듣는다. 더미가 반응할 때마다 다시 센다
ASIDE = "(이름을 부르지 않고 이어서 들린 말이다. 앞 대화에 이어지거나 너에게 하는 말이면 반응하고, 옆 사람끼리 하는 말이나 뜻 모를 말이면 아무 도구도 부르지 말고 '음'만 답한다) "
LONGEST = 12.0  # 초. 시끄러운 곳에서 말이 끝나지 않을 때 자르는 길이


def say_line(*a):
    print(*a, end="\r\n", flush=True)


class Edith:
    def __init__(self, url):
        self.url = url

    def post(self, path, body=None, timeout=5):
        try:
            r = urllib.request.Request(self.url + path, json.dumps(body or {}).encode())
            return json.load(urllib.request.urlopen(r, timeout=timeout))
        except urllib.error.HTTPError as e:
            return json.loads(e.read() or b"{}")
        except OSError as e:
            return {"error": f"진행자에 닿지 않습니다: {e}"}


TOOLS = ("edith", "edith_cup", "edith_stop", "edith_status")


class Astra:
    """codex app-server 하나를 켜 두고 같은 대화를 이어 간다."""

    def __init__(self, url, model, effort):
        tool = {t: {"approval_mode": "approve"} for t in TOOLS}
        self.log = open(HERE.parent / "out/listen_codex.log", "w") if (HERE.parent / "out").is_dir() else subprocess.DEVNULL
        self.p = subprocess.Popen(["codex", "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log, text=True, cwd=HERE)
        self.n, self.wait, self.lock = 0, {}, threading.Lock()
        self.turn, self.sent, self.idle = None, 0.0, threading.Event()
        self.silent = self.did = lambda: None  # 답이 끝나면, 동작을 부르면
        self.idle.set()
        threading.Thread(target=self._read, daemon=True).start()
        self.call("initialize", {"clientInfo": {"name": "edith-listen", "version": "1"}})
        self._write({"method": "initialized"})
        r = self.call("thread/start", {
            "model": model, "cwd": str(HERE), "sandbox": "read-only", "approvalPolicy": "never", "ephemeral": True,
            "config": {"model_reasoning_effort": effort,
                       "mcp_servers": {"edith": {"command": sys.executable, "args": [str(HERE / "edith_mcp.py"), url], "tools": tool}}}})
        self.thread, self.effort = r["thread"]["id"], effort

    def _write(self, m):
        with self.lock:
            self.p.stdin.write(json.dumps(m, ensure_ascii=False) + "\n")
            self.p.stdin.flush()

    def call(self, method, params, timeout=40):
        with self.lock:
            self.n += 1
            n = self.n
        q = self.wait[n] = queue.Queue()
        self._write({"id": n, "method": method, "params": params})
        try:
            m = q.get(timeout=timeout)
        except queue.Empty:
            raise RuntimeError(f"Codex 가 {method} 에 답하지 않습니다") from None
        if "error" in m:
            raise RuntimeError(f"{method}: {m['error'].get('message')}")
        return m["result"]

    def _read(self):
        for line in self.p.stdout:
            try:
                m = json.loads(line)
            except ValueError:
                continue
            if "method" not in m:
                q = self.wait.pop(m.get("id"), None)
                if q:
                    q.put(m)
            elif "id" in m:  # 허락을 묻는 요청. 여기서 대신 허락하지 않는다
                if m["method"] == "mcpServer/elicitation/request":
                    self._write({"id": m["id"], "result": {"action": "decline", "content": None}})
                else:
                    self._write({"id": m["id"], "error": {"code": -32000, "message": "허락하지 않음"}})
            else:
                self._event(m["method"], m.get("params") or {})
        self.idle.set()
        say_line("Codex 가 꺼졌습니다. 다시 켜세요")

    def _event(self, name, p):
        item, took = p.get("item") or {}, f"{time.monotonic() - self.sent:.1f}초"
        if name == "item/started" and item.get("type") == "mcpToolCall":
            self.did()
            a = item.get("arguments") or {}
            say_line(f"  더미 ({took}): {a.get('mood') or item.get('tool')} {a.get('say', '')}")
        elif name == "item/completed" and item.get("type") == "mcpToolCall" and item.get("status") == "failed":
            say_line("  도구 실패:", json.dumps(item.get("error") or item.get("result"), ensure_ascii=False)[:200])
        elif name == "error":
            say_line("  Codex:", str((p.get("error") or {}).get("message"))[:200])
        elif name == "turn/completed" and (p.get("turn") or {}).get("id") == self.turn:
            self.turn = None
            self.idle.set()
            self.silent()  # 이미 반응 중이면 진행자가 끊지 않는다

    def cancel(self):
        turn, self.turn = self.turn, None
        if turn:
            try:
                self.call("turn/interrupt", {"threadId": self.thread, "turnId": turn}, 5)
            except RuntimeError:
                pass
        self.idle.set()

    def tell(self, text):
        self.cancel()  # 앞말에 답하던 중이면 새 말이 먼저다
        self.sent = time.monotonic()
        self.idle.clear()
        r = self.call("turn/start", {"threadId": self.thread, "effort": self.effort, "input": [{"type": "text", "text": text}]})
        self.turn = r["turn"]["id"]


class Claude:
    """claude 를 켜 두고 같은 대화를 이어 간다. 쓰는 법은 Astra 와 같다. edith 도구 말고는 아무것도 못 한다."""

    def __init__(self, url, model, effort):
        mcp = {"mcpServers": {"edith": {"command": sys.executable, "args": [str(HERE / "edith_mcp.py"), url]}}}
        self.log = open(HERE.parent / "out/listen_claude.log", "w") if (HERE.parent / "out").is_dir() else subprocess.DEVNULL
        self.empty = tempfile.TemporaryDirectory(prefix="dummy-")  # 다른 지침이 섞이지 않게 빈 폴더에서 켠다
        self.p = subprocess.Popen(
            ["claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
             "--include-partial-messages", "--model", model, "--effort", effort, "--system-prompt", (HERE / "AGENTS.md").read_text(),
             "--tools", "", "--allowedTools", ",".join(f"mcp__edith__{t}" for t in TOOLS), "--mcp-config", json.dumps(mcp),
             "--strict-mcp-config", "--setting-sources", "", "--disable-slash-commands", "--no-session-persistence"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log, text=True, cwd=self.empty.name)
        self.lock, self.left, self.sent, self.idle = threading.Lock(), 0, 0.0, threading.Event()
        self.silent = self.did = lambda: None
        self.idle.set()
        threading.Thread(target=self._read, daemon=True).start()

    def _write(self, m):
        with self.lock:
            self.p.stdin.write(json.dumps(m, ensure_ascii=False) + "\n")
            self.p.stdin.flush()

    def _read(self):
        for line in self.p.stdout:
            try:
                m = json.loads(line)
            except ValueError:
                continue
            took = f"{time.monotonic() - self.sent:.1f}초"
            if m.get("type") == "system" and m.get("subtype") == "init":
                bad = [x for x in m.get("mcp_servers", []) if x.get("status") not in ("connected", "pending")]
                if bad:
                    say_line("  도구에 연결하지 못했습니다:", bad)
            elif m.get("type") == "assistant":
                for c in m["message"].get("content", []):
                    if c.get("type") == "tool_use":
                        self.did()
                        a = c.get("input") or {}
                        say_line(f"  더미 ({took}): {a.get('mood') or c['name'].rsplit('__', 1)[-1]} {a.get('say', '')}")
            elif m.get("type") == "user" and isinstance(m["message"].get("content"), list):
                for c in m["message"]["content"]:
                    if c.get("type") == "tool_result" and c.get("is_error"):
                        say_line("  도구 실패:", json.dumps(c.get("content"), ensure_ascii=False)[:200])
            elif m.get("type") == "result":
                self.left = max(0, self.left - 1)
                if m.get("is_error") and m.get("subtype") == "success":
                    say_line("  클로드:", str(m.get("result"))[:200])
                if not self.left:
                    self.idle.set()
                    self.silent()
        self.idle.set()
        say_line("클로드가 꺼졌습니다. 다시 켜세요")

    def cancel(self):
        if not self.idle.is_set():
            self._write({"type": "control_request", "request_id": f"stop-{time.monotonic()}", "request": {"subtype": "interrupt"}})
            self.idle.wait(3)
            self.idle.set()

    def tell(self, text):
        self.cancel()  # 앞말에 답하던 중이면 새 말이 먼저다
        self.sent, self.left = time.monotonic(), 1
        self.idle.clear()
        self._write({"type": "user", "message": {"role": "user", "content": text}})


class Ears:
    def __init__(self, size):
        from faster_whisper import WhisperModel
        import numpy
        self.level = lambda v: None  # 0.1초마다 소리 크기를 받는 곳
        self.np, self.model = numpy, WhisperModel(size, device="cpu", compute_type="int8", cpu_threads=4)
        self.write(numpy.zeros(RATE, dtype=numpy.float32))  # 첫 말이 늦지 않게 한 번 돌려 둔다

    def stream(self):
        """마이크를 계속 들으며 말 한 토막씩 내준다."""
        yield from self.split(self._mic())

    @staticmethod
    def _mic():
        """녹음이 멈추거나 끊기면 다시 켠다. 소리 장치가 바뀌면 rec 이 조용히 멈추는 일이 있다."""
        first = True
        while True:
            p = subprocess.Popen(["rec", "-q", "-t", "raw", "-r", str(RATE), "-c", "1", "-b", "16", "-e", "signed", "-"],
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            q = queue.Queue()

            def pump(p=p, q=q):  # 받아쓰는 동안에도 마이크 소리를 놓치지 않는다
                for raw in iter(lambda: p.stdout.read(RATE // 10 * 2), b""):
                    q.put(raw)
                q.put(None)
            threading.Thread(target=pump, daemon=True).start()
            try:
                while True:
                    raw = q.get(timeout=3)
                    if raw is None:
                        break
                    if first:
                        say_line("마이크 켜짐")
                        first = False
                    yield raw
            except queue.Empty:
                pass
            finally:
                p.kill()
            say_line("마이크가 멈춰 다시 켭니다")
            first = True
            time.sleep(0.5)

    def split(self, chunks):
        from faster_whisper.vad import VadOptions, get_speech_timestamps
        opt = VadOptions(threshold=0.5, min_speech_duration_ms=120, min_silence_duration_ms=int(QUIET * 1000), speech_pad_ms=200)
        buf, loud, n = self.np.zeros(0, dtype=self.np.float32), 0.0, 0
        for raw in chunks:
            new = self.np.frombuffer(raw[:len(raw) // 2 * 2], dtype=self.np.int16).astype(self.np.float32) / 32768
            buf = self.np.concatenate([buf, new])
            n, loud = n + 1, max(loud, float(abs(new).max()) if len(new) else 0)
            if len(new):
                self.level(float((new * new).mean()) ** 0.5)
            if n == 50 and loud < 0.001:
                say_line("마이크가 무음입니다. 시스템 설정의 개인정보 보호, 마이크에서 이 터미널 앱을 켜고 입력 장치를 확인하세요")
            top = float(abs(buf).max())
            talk = get_speech_timestamps(buf * min(20, 0.6 / top), opt) if top > 0.003 else []
            if not talk:
                buf = buf[-RATE // 2:]
            elif len(buf) - talk[-1]["end"] > (QUIET - 0.2) * RATE or len(buf) > LONGEST * RATE:
                yield buf[max(0, talk[0]["start"] - RATE // 5):]
                buf = self.np.zeros(0, dtype=self.np.float32)

    def write(self, sound, hint="로봇 더미에게 말을 건다. 바보 같은 농담도 한다."):
        sound = sound * min(20, 0.6 / max(1e-4, float(abs(sound).max())))  # 작게 들어온 말을 키운다
        parts, _ = self.model.transcribe(sound, language="ko", beam_size=1, vad_filter=True, condition_on_previous_text=False,
                                         without_timestamps=True, temperature=0, max_new_tokens=48, repetition_penalty=1.2, initial_prompt=hint)
        return " ".join(s.text.strip() for s in parts if s.no_speech_prob < 0.7).strip()


class Talk:
    def __init__(self, edith, astra, ears):
        self.edith, self.astra, self.ears, self.stopped = edith, astra, ears, False
        self.called_at = self.chat_until = 0.0
        astra.did = self._more
        self.chat = CHAT
        self.nod = "always"  # 부르면 늘 듣는 동작을 한다. True 면 카메라에 얼굴이 보일 때만(--face-only)
        self.open_until = 0.0  # 이때까지는 이름을 부르지 않아도 듣는다
        self.quiet, self.loud, self.size = 0.005, 0.03, queue.Queue(1)
        ears.level = self.level
        threading.Thread(target=self._eyes, daemon=True).start()

    def level(self, v):
        """주변 소음과 큰 소리를 따라가며 0~1 로 맞춘다. 부른 뒤 듣는 동안에만 얼굴에 보낸다."""
        self.quiet += (v - self.quiet) * (0.3 if v < self.quiet else 0.01)
        self.loud = max(v, self.loud * 0.995, self.quiet * 3, 0.004)
        if time.monotonic() < self.open_until and self.size.empty():
            x = (v - self.quiet * 1.3) / max(1e-4, self.loud - self.quiet * 1.3)
            self.size.put(round(min(1.0, max(0.0, x)) ** 0.6, 2))

    def _eyes(self):  # 보내느라 듣기가 늦어지지 않게 따로 보낸다
        while True:
            self.edith.post("/phase", {"phase": "level", "level": self.size.get()}, 1)

    def _more(self):  # 두뇌가 동작을 불렀다. 대화가 이어지는 중이다
        if self.chat and self.chat_until:
            self.chat_until = time.monotonic() + self.chat

    def stop(self):
        self.chat_until = 0.0
        r = self.edith.post("/stop")
        self.stopped = True
        say_line("정지:", r.get("ok") or r.get("error"))
        self.astra.cancel()
        self.edith.post("/stop")  # 끊기 직전에 나간 동작이 있었을 수 있으니 한 번 더

    def home(self):
        r = self.edith.post("/home", timeout=30)
        self.stopped = self.stopped and "ok" not in r
        say_line(r.get("ok") or r.get("error"))

    def heard(self, sound):
        t = time.monotonic()
        if t < self.open_until:
            self.edith.post("/phase", {"phase": "think"})  # 불러 놓고 한 말이니 받아쓰는 동안에도 알아들은 티를 낸다
        text = self.ears.write(sound)
        took, called, waiting = f"{time.monotonic() - t:.1f}초", ALONE.search(text) or WAKE.search(text) or LOOSE.search(text), t < self.open_until
        if STOP.search(text) and len(text) < 25:  # 멈추는 말은 누가 해도 듣는다
            say_line(f"나 ({took}): {text}")
            return self.stop()
        if waiting and not called and (not text or NOISE.search(text)):
            self.open_until = max(self.open_until, min(time.monotonic() + 4, self.called_at + 16))
            self.edith.post("/phase", {"phase": "listen"})
            return None
        if text and not (called or waiting) and t < self.chat_until and len(text) > 3 and not NOISE.search(text) and not self.stopped:
            say_line(f"나 ({took}, 이어서): {text}")
            self.astra.idle.wait(4)  # 앞말에 반응하는 것을 끊지 않는다
            return self.astra.tell(ASIDE + text)
        if not text or not (called or waiting):
            return say_line(f"  (부르지 않은 말: {text})") if text else None
        say_line(f"나 ({took}): {text}")
        if self.stopped:
            return say_line("정지한 상태입니다. 주변을 보고 h 를 누르면 다시 시작합니다")
        rest = text[called.end():].strip() if called else text
        if not rest:
            return self.listen()
        if called:
            self.listen()  # 한 번에 말해도 듣는 동작부터 한다
            self.edith.post("/phase", {"phase": "think"})
        self.open_until = 0.0
        self.chat_until = time.monotonic() + self.chat if self.chat else 0.0
        self.astra.tell(rest)

    def listen(self, move=None):
        self.called_at = time.monotonic()
        self.open_until = self.called_at + FOLLOW
        self.edith.post("/phase", {"phase": "listen", "move": move or self.nod})  # 부르면 바로 듣는 얼굴과 듣는 동작
        say_line("  듣고 있어요...")


def keys(talk):
    old = termios.tcgetattr(sys.stdin)
    say_line('준비됐습니다. "헤이 더미, 춤춰 줘" 처럼 말하세요.  s: 정지, h: 다시 시작, 스페이스: 안 부르고 말하기, q: 끝내기')

    def hear():
        for sound in talk.ears.stream():
            run(talk, sound)
        say_line("마이크가 끊겼습니다. 다시 켜세요")
    threading.Thread(target=hear, daemon=True).start()
    try:
        tty.setcbreak(sys.stdin)
        while True:
            if not select.select([sys.stdin], [], [], 0.2)[0]:
                continue
            k = os.read(sys.stdin.fileno(), 1).decode(errors="ignore").lower()
            if k == "q":
                return
            act = {"s": talk.stop, "h": talk.home, " ": lambda: talk.listen("always")}.get(k)
            if act:
                threading.Thread(target=act, daemon=True).start()
    except KeyboardInterrupt:
        pass
    finally:
        termios.tcsetattr(sys.stdin, termios.TCSADRAIN, old)


def run(talk, sound):
    try:
        talk.heard(sound)
    except Exception as e:
        talk.astra.idle.set()
        talk.edith.post("/phase", {"phase": "idle"})
        say_line("못 했습니다:", e)


def main():
    p = argparse.ArgumentParser(description="더미에게 목소리로 말 걸기")
    p.add_argument("--edith", default="http://127.0.0.1:8090")
    p.add_argument("--brain", choices=["astra", "claude"], default="astra", help="말을 듣고 동작을 고를 두뇌")
    p.add_argument("--model", default=os.environ.get("EDITH_MODEL"), help="안 주면 아스트라는 gpt-6.3-astra, 클로드는 sonnet")
    p.add_argument("--chat", type=float, default=CHAT, help="한 번 부른 뒤 이름 없이 이어 듣는 시간(초). 0 이면 매번 불러야 한다")
    p.add_argument("--face-only", action="store_true", help="카메라에 사람 얼굴이 보일 때만 팔이 듣는 동작을 한다")
    p.add_argument("--effort", default="low")
    p.add_argument("--ears", default="base", help="faster-whisper 모델. small 은 더 정확하지만 세 배쯤 느리다")
    p.add_argument("--wav", nargs="*", help="시험용: 마이크 대신 소리 파일(16kHz, 한 줄기)을 차례로 듣는다")
    a = p.parse_args()
    for k in range(30):  # 진행자를 다시 켜는 중일 수 있으니 30초쯤 기다린다
        try:
            urllib.request.urlopen(a.edith + "/status", timeout=3).read()
            break
        except OSError:
            if k == 0:
                say_line("진행자를 기다리는 중...")
            time.sleep(1)
    else:
        sys.exit("진행자가 꺼져 있습니다. 먼저: python3 edith/edith.py")
    say_line("귀와", "아스트라를" if a.brain == "astra" else "클로드를", "깨우는 중...")
    brain = Astra(a.edith, a.model or "gpt-6.3-astra", a.effort) if a.brain == "astra" else Claude(a.edith, a.model or "sonnet", a.effort)
    talk = Talk(Edith(a.edith), brain, Ears(a.ears))
    talk.chat = a.chat
    if a.face_only:
        talk.nod = True
    talk.astra.tell("(준비 신호다. 도구를 부르지 말고 '응' 한 글자만 답한다)")  # 첫 마디가 늦지 않게
    talk.astra.idle.wait(30)
    talk.astra.silent = lambda: talk.edith.post("/phase", {"phase": "idle"})
    try:
        if a.wav is None:
            return keys(talk)
        import wave
        for f in a.wav:
            with wave.open(f) as w:
                raw = w.readframes(w.getnframes()) + bytes(RATE * 2)
            say_line(f"[{Path(f).name}]")
            for sound in talk.ears.split(raw[i:i + RATE // 10 * 2] for i in range(0, len(raw), RATE // 10 * 2)):
                run(talk, sound)
            talk.astra.idle.wait(60)
            time.sleep(0.5)
    finally:
        talk.astra.p.terminate()


if __name__ == "__main__":
    main()
