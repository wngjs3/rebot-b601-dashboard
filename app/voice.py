"""음성 대화: 사람 말(글자) → Codex CLI(Astra) → 답 문장 + 제스처 이름 → rebot_moves 로 제스처.

Codex 는 `codex exec` 로 한 번씩 부른다(로그인은 Codex CLI 것을 그대로 쓴다. 키를 여기 두지 않는다).
제스처는 rebot_moves/live.py 가 이 서버의 /api/move 로 보낸다. 즉 대시보드의 한계·속도 제한을 탄다.
실물 로봇은 움직이지 않는다(Live 의 real_minutes=0). 시뮬레이션 연결에서만 팔이 움직인다.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "rebot_moves"))

MODEL = os.environ.get("VOICE_MODEL", "gpt-6.3-astra")
SKIP = {"ack", "think", "tease"}  # 서버가 직접 쓰는 것, 물건을 쥐고 있어야 하는 것
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["reply", "gesture"],
          "properties": {"reply": {"type": "string"}, "gesture": {"type": "string"}}}


class Voice:
    def __init__(self, url: str):
        self.url = url
        self.history: list[tuple[str, str]] = []
        self.lock = threading.Lock()
        self._live = None
        self.moves = json.loads((ROOT / "rebot_moves" / "moves.json").read_text())["moves"]
        self.work = Path(tempfile.mkdtemp(prefix="rebot-voice-"))
        (self.work / "schema.json").write_text(json.dumps(SCHEMA))

    def gestures(self) -> dict:
        return {k: v["meaning"] for k, v in self.moves.items() if k not in SKIP}

    def _gesture(self, name: str) -> str | None:
        """제스처를 시작한다. 안 되면 까닭을 돌려준다(대화는 계속한다)."""
        try:
            if self._live is None:
                from live import Live
                from rebot import Robot

                self._live = Live(Robot(self.url))
            if name == "finish":
                self._live.finish()
            else:
                self._live.gesture(name)
            return None
        except Exception as e:
            return str(e)[:200]

    def _prompt(self, text: str) -> str:
        menu = "\n".join(f"- {k}: {v['meaning']} / {v.get('when', '')}" for k, v in self.moves.items() if k not in SKIP)
        past = "\n".join(f"사람: {u}\n로봇: {a}" for u, a in self.history[-8:])
        return (
            "너는 책상 위에 놓인 작은 로봇 팔 reBot 이다. 사람과 음성으로 대화한다. 파일을 읽거나 명령을 실행하지 말고 바로 답만 한다.\n"
            "reply: 소리 내어 읽을 답. 사람이 쓴 언어로, 한두 문장, 기호나 이모지 없이 말하듯이.\n"
            "gesture: 답과 어울리는 몸짓 이름 하나. 사람이 몸짓을 해 달라고 하면(예: 하이파이브 하자 → highfive) 그 몸짓을 고른다. "
            "아래 목록에서만 고르고, 어울리는 것이 없으면 none.\n"
            f"{menu}\n\n지금까지의 대화:\n{past or '(없음)'}\n\n사람: {text}"
        )

    def chat(self, text: str) -> dict:
        text = text.strip()
        if not text:
            raise ValueError("빈 말입니다.")
        with self.lock:  # 한 번에 한 마디씩
            t0 = time.time()
            err = self._gesture("ack")  # 알아듣자마자 끄덕
            think = threading.Timer(1.8, self._gesture, ["think"])  # 답이 늦으면 생각하는 몸짓
            if err is None:
                think.start()
            out = self.work / "out.json"
            out.unlink(missing_ok=True)
            try:
                p = subprocess.run(
                    ["codex", "exec", "-m", MODEL, "--skip-git-repo-check", "--ephemeral", "--ignore-user-config",
                     "--ignore-rules", "-c", "model_reasoning_effort=low", "-s", "read-only", "-C", str(self.work),
                     "--output-schema", str(self.work / "schema.json"), "-o", str(out), self._prompt(text)],
                    stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=90)
                if not out.exists():
                    raise RuntimeError("Codex 가 답을 내지 않았습니다: " + (p.stderr or p.stdout)[-300:])
                ans = json.loads(out.read_text())
                reply, g = str(ans["reply"]).strip(), str(ans["gesture"]).strip()
            except subprocess.TimeoutExpired:
                raise RuntimeError("Codex 응답이 90초를 넘겼습니다.")
            finally:
                think.cancel()
            if g not in self.moves or g in SKIP:
                g = "none"
            if err is None:
                err = self._gesture(g if g != "none" else "finish")
            self.history.append((text, reply))
            return {"reply": reply, "gesture": g, "gesture_error": err, "seconds": round(time.time() - t0, 1), "model": MODEL}

    def reset(self):
        self.history.clear()
        self._gesture("finish")
