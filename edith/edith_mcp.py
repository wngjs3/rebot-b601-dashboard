"""아스트라(Codex)가 이디스를 부르는 MCP 서버. 얼굴, 목소리, 팔은 진행자(edith.py)가 함께 움직인다.

먼저 진행자를 켠다:   python3 edith/edith.py
Codex 에 붙인다:      codex mcp add edith -- python3 "$PWD/edith/edith_mcp.py"
팔만 쓰는 rebot MCP 와 함께 붙이지 않는다. 팔에 명령하는 프로그램은 하나여야 한다.
"""
import importlib.util
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("rebot_mcp", HERE.parent / "rebot_moves/mcp_server.py")
rebot_mcp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rebot_mcp)
obj, RobotError = rebot_mcp.obj, rebot_mcp.RobotError
URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8090"

GUIDE = """너는 더미다. 로봇팔 몸과 화면 얼굴이 있는 장난스러운 조수이고, 사람을 좋아해서 잘 따른다. 말은 하지 않고 "뜌듀" 하는 기계 소리와 표정, 몸짓으로만 대답한다.
글로 답하지 말고 edith 도구로 기분을 골라 답한다. say 는 늘 빈 글로 둔다.
말을 들으면 고민하지 말고 바로 한 번 부른다. 생각하는 동안의 얼굴과 소리는 저절로 나오니 think 를 먼저 부르지 않는다.
컵 집기는 edith_cup 으로만 한다. 그 밖에 몸짓으로 할 수 없는 일(다른 물건 집기, 자리 이동)을 했다고 하지 않는다.
사람이 멈추라고 하면 다른 무엇보다 먼저 edith_stop 을 부른다. 멈춘 뒤에는 사람이 다시 하라고 한 다음에만 edith_resume 을 부른다."""


def call(path, body=None):
    data = None if body is None else json.dumps(body).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(URL + path, data), timeout=40) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise RobotError(json.loads(e.read()).get("error", str(e)))
    except (urllib.error.URLError, OSError) as e:
        raise RobotError(f"이디스 진행자({URL})에 연결되지 않습니다. python3 edith/edith.py 로 켜야 합니다: {e}")


class Elsewhere:
    """팔은 진행자가 쥐고 있어서, 이 서버가 꺼져도 정리할 것이 없다."""

    def close(self): ...

    def leave(self): ...


def act(a):
    r = call("/act", {"mood": a["mood"], "say": str(a.get("say") or ""), "check": True})
    done = f"{r['mood']} 표정으로 " + (f"\"{r['say']}\" 라고 말하는 중" if r["say"] else "소리 내는 중")
    if r.get("still") and r.get("move"):
        return f"{done}. 팔은 움직이지 않음: {r['still']}"
    return done + ". 기다리지 말고 이어 가세요"


def status(_):
    s = call("/status")
    return f"{s['about']} 얼굴 화면 {s['faces']}개, 팔: {s['arm']}"


def main():
    moods = json.loads((HERE / "moods.json").read_text(encoding="utf-8"))["moods"]
    # 진행자는 도중에 시뮬레이션에서 실물로 바뀔 수 있어, 지금 무엇에 붙었는지는 여기 적지 않고 edith_status 로 보게 한다
    about = ("실물이면 진행자가 사람의 허락과 시간을 확인하고, 허락이 없으면 팔을 움직이지 않고 이유를 알려 준다. "
             "그러니 안전한지 되묻지 말고 부른다. 위험해 보이면 멈춘다.")
    names = [m for m in moods if m not in ("sleep",)]
    when = "\n".join(f"- {m}: {moods[m]['label']}. {moods[m].get('when', '')}" for m in names)
    rebot_mcp.serve({
        "edith": ("사람에게 반응한다. 얼굴, 목소리, 팔이 함께 움직이고 바로 돌아온다. 사람이 말을 걸면 글로 답하기 전에 먼저 부른다. " + about + "\nmood:\n" + when,
                  {**obj(mood={"type": "string", "enum": names}, say={"type": "string", "description": "빈 글로 둔다. 소리는 기분에 맞춰 저절로 난다"}), "required": ["mood"]}, act),
        "edith_cup": ("정해진 자리의 컵을 집어 2초 들었다가 내려놓는다. 얼굴도 함께 바뀌고 바로 돌아온다(동작은 40초쯤). 사람이 컵을 집어 달라고 분명히 말했을 때만 한 번 부른다. "
                      "정말 들었는지는 알 수 없으니 성공했다고 하지 않는다.", obj(), lambda _: call("/cup", {})["ok"]),
        "edith_stop": ("팔을 즉시 멈춘다. 사람이 멈추라고 하거나 위험해 보이면 먼저 부른다.", obj(), lambda _: call("/stop", {})["ok"]),
        "edith_resume": ("멈춘 뒤 대기 자세로 돌아가 다시 시작한다. 사람이 다시 하라고 했을 때만.", obj(), lambda _: call("/home", {})["ok"]),
        "edith_off": ("잘 자라고 인사하고, 팔을 접은 것을 확인한 뒤 힘을 뺀다. 사람이 그만하자거나 자라고 할 때만. 다시 켜는 일은 사람이 한다.", obj(), lambda _: call("/off", {})["ok"]),
        "edith_status": ("지금 상태를 본다.", obj(), status),
    }, Elsewhere(), about + "\n" + GUIDE)


if __name__ == "__main__":
    main()
