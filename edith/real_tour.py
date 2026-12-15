"""실물에서 제스처를 하나씩 해 본다. 사이마다 대기 자세에서 쉰다. 이상하면 멈추고 끝낸다.

진행자를 실물로 켠 뒤에만 쓴다: python3 edith/real_tour.py [제스처 ...]
"""
import json
import sys
import time
import urllib.error
import urllib.request

EDITH, ROBOT = "http://127.0.0.1:8090", "http://127.0.0.1:8000"
# 작은 동작부터. highfive 는 사람 손이 닿는 동작이라 뺐다
ORDER = ["ack", "nod", "nod_fun", "curious", "think", "done", "no", "dunno", "sad",
         "greet", "wave", "tease", "giggle", "follow", "yay", "dance", "wake"]
MOODS = {m.get("move"): k for k, m in json.load(open(__file__.replace("real_tour.py", "moods.json")))["moods"].items() if m.get("move")}


def call(url, body=None):
    data = None if body is None else json.dumps(body).encode()
    try:
        return json.load(urllib.request.urlopen(urllib.request.Request(url, data), timeout=30))
    except urllib.error.HTTPError as e:
        raise SystemExit(f"중단: {e.read().decode()}")


def rest(limit):
    """멎을 때까지 기다리며 가장 크게 벌어진 차이를 잰다."""
    lag, still, end = 0.0, 0, time.monotonic() + limit
    while time.monotonic() < end and still < 8:
        s = call(ROBOT + "/api/state")
        if s["status"] != "enabled":
            call(EDITH + "/stop", {})
            raise SystemExit(f"중단: 로봇 상태 {s['status']} {s['message']}")
        lag = max([lag] + [abs(j["pos"] - j["target"]) for j in s["joints"][:6]])
        still = 0 if s["moving"] else still + 1
        time.sleep(0.1)
    return lag, max(j["temp"] or 0 for j in s["joints"]), still >= 8


try:
    if call(ROBOT + "/api/state")["mode"] != "real":
        raise SystemExit("실물이 아닙니다")
    for name in sys.argv[1:] or ORDER:
        call(EDITH + "/act", {"mood": MOODS[name]})
        time.sleep(0.6)
        if name == "think":  # 되풀이하는 동작이라 접어 준다
            time.sleep(4)
            call(EDITH + "/act", {"mood": "calm"})
        lag, hot, ok = rest(25)
        arm = call(EDITH + "/status")["arm"]
        print(f"{name}: 최대 차이 {lag:.1f}도, 온도 {hot:.0f}도, 팔 {arm}", flush=True)
        if not ok or hot > 60 or not str(arm).startswith((name, "calm", "think")):
            call(EDITH + "/stop", {})
            raise SystemExit("중단: 멎지 않거나 뜨겁거나 거절됨")
        time.sleep(1.5)
except KeyboardInterrupt:
    call(EDITH + "/stop", {})
    print("멈췄습니다")
