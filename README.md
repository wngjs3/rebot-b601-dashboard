# reBot B601-RS 웹 대시보드

Seeed reBot Arm B601-RS(RobStride 모터 7개: J1–J3 RS06, J4–J6·그리퍼 RS00, CAN 1 Mbps)를
브라우저에서 확인·제어하는 대시보드.

## 실행

```bash
./run.sh
```

브라우저에서 http://127.0.0.1:8000 을 연다. 하드웨어 없이 보려면 「시뮬레이션 연결」.

## 실제 로봇 연결 (macOS)

로봇은 USB-CAN 어댑터(`XCAN-USB`, PCAN-USB 호환 `0c72:000c`)로 연결된다. 시리얼 포트가 아니라서
macOS 에서는 PCAN 사용자 공간 드라이버 **libPCBUSB** 가 있어야 한다 (Seeed Quick Start 의 macOS 절차).

1. [PCBUSB 라이브러리](https://raw.githubusercontent.com/tianrking/motorbridge/main/third_party/pcan/macos/macOS_Library_for_PCANUSB_v0.13.tar.gz)를
   받아 `libPCBUSB.dylib` 을 `~/.local/lib/` (또는 `/usr/local/lib/`)에 두고, 같은 폴더에 `PCBUSB` 라는 심볼릭 링크를 만든다.
2. `./run.sh` (라이브러리 경로를 `DYLD_FALLBACK_LIBRARY_PATH` 로 넣어 준다) → 「실제 로봇 연결」.
3. 48V 전원이 꺼져 있으면 상태가 **전원 공급 대기**로 표시되고, 전원을 넣으면 1초 안에 **모터 응답 중**으로 바뀐다.
4. 주변 안전 확인 → 「토크 ON」 → 목표값 입력 후 「시작」, 또는 「실시간 모드」.

연결 확인만 따로 하려면:

```bash
DYLD_FALLBACK_LIBRARY_PATH=$HOME/.local/lib uv run motorbridge-cli scan --vendor robstride --channel can0 --start-id 1 --end-id 7
```

## 안전 장치

- 조인트 소프트 한계·속도 제한(기본 20°/s, 상한 60°/s): `config/robot.yaml`. SDK 자체에는 한계가 없다.
- 「비상 정지」= 즉시 토크 해제(팔이 중력으로 내려간다). 「정지(Hold)」= 그 자리에서 멈추고 토크 유지.
- 토크 ON 시 현재 실측 위치를 목표로 잡아 튀지 않는다. 연결 시 실측이 한계 밖이면 토크 ON 을 막는다(영점/방향 불일치 방지).
- 명령–실측 오차가 25° 를 넘으면 현재 위치에서 멈춘다. 브라우저 연결이 끊겨도 멈춘다. 서버 종료 시 토크 해제.
- 없는 것: 작업 공간/바닥/자기 충돌 검사. 처음엔 낮은 속도·작은 각도로.

## 제어 인터페이스

모든 경로(대시보드, 외부 API, Dream 브리지)가 `app/robot.py` 의 `RobotService` 하나를 거친다. 각도 단위 deg.

| 요청 | 설명 |
|---|---|
| `GET /api/state` | 연결/전원/토크 상태, 조인트별 현재·목표 각도, 속도·토크·온도 |
| `POST /api/connect` `{"mode":"real"\|"sim"}` | 연결 |
| `POST /api/enable` `{"confirm_safe":true}` | 토크 ON |
| `POST /api/move` `{"targets":{"0":30,"6":100},"speed":20}` | 목표 이동 (index 0–5 = J1–J6, 6 = 그리퍼). 한계 밖이면 거부, `"clamp":true` 면 잘라서 적용 |
| `POST /api/hold` · `/api/disable` · `/api/estop` | 정지 · 토크 OFF · 비상 정지 |
| `POST /api/pose/{initial\|rest}/save` · `/go` | 현재 자세를 저장(`config/*_pose.json`) · 그 자세로 이동. `rest` = 전원 없을 때의 기본 자세 |
| `POST /api/park` | 기본(rest) 자세로 이동한 뒤 도착하면 토크 OFF |
| `POST /api/zero/{index}` | 현재 위치를 그 조인트의 영점(0°)으로 설정 (토크 OFF 에서만) |
| `WS /ws` | 상태 20 Hz 수신, `{"type":"jog","joint":1,"deg":45}` 로 실시간 조그 |

## 음성 대화 + 제스처 (`/chat`)

`./run.sh` 후 Chrome 에서 http://127.0.0.1:8000/chat 을 연다. 왼쪽에 로봇 3D 화면, 오른쪽에 대화창이 나온다.

1. 왼쪽 위 「시뮬레이션 로봇 켜기」를 누른다 (초기 자세에서 토크 ON).
2. 「🎤 음성 대화」를 누르고 말하거나 글자로 입력한다. 예: "하이파이브 하자".
3. 답이 글자와 소리로 나오고, 답 아래에 고른 몸짓 이름이 보이며 팔이 그 몸짓을 한다.

- 답과 몸짓은 Codex CLI 가 고른다 (`codex exec -m gpt-6.3-astra`, `app/voice.py`). **이 컴퓨터에 Codex CLI 가 설치·로그인돼 있어야 한다.**
  모델은 환경변수 `VOICE_MODEL` 로 바꾼다.
- 몸짓은 `rebot_moves/moves.json` 의 것이다. 말이 끝나면 먼저 끄덕이고(ack), 답을 기다리는 동안 생각하는 몸짓(think)을 한다.
- 음성 인식·읽기는 브라우저 내장 기능이다. 음성 인식은 Chrome 에서 된다.
- 실물 로봇이 연결돼 있으면 이 화면은 팔을 움직이지 않는다 (시뮬레이션 전용).
- 몸짓은 `config/initial_pose.json` 의 초기 자세를 기준으로 만들어져 있다. 이 값을 바꾸면 관절 한계를 넘어 시작하지 않을 수 있다.

확인한 것: 시뮬레이션에서 글자 입력으로 highfive, sad, curious, yay 가 골라지고 팔이 움직였다 (답까지 8~12초).
마이크 입력과 소리 출력은 사람이 브라우저에서 직접 확인해야 한다.

## Dream-1 (Dream Labs)

카메라 영상 + 지시문을 Dream-1 에 보내고, 돌아온 관절 목표로 팔을 움직인다 (`app/dream_bridge.py`).
설정은 `dream1/` 에서 시뮬레이션으로 확인한 reBot B601-RS 방식이다 (YAM 아님): 팔 파일
`dream1/arm/rebot-rs.json`, 오른팔 자리 한 팔, overhead 카메라 한 대, 손목 카메라 2대는 검은 화면.

1. 키: `.env.example` 을 `.env` 로 복사해 `DREAM_API_KEY` 를 넣는다 (또는 `~/.dreamlabs/credentials`). 코드에 넣지 않는다.
2. `./run.sh` → 「시뮬레이션 연결」(저장된 초기 자세에서 시작) 또는 「실제 로봇 연결」 → 「토크 ON」.
3. 아래 DREAM-1 패널에서 카메라(아이폰 연속성 카메라 등)를 고르고 「카메라 켜기」. 브라우저가 16:9 로 잘라 초당 10장을 보낸다.
   다른 프로세스가 보낼 때는 `POST /api/camera/overhead` (본문 = JPEG).
4. 지시문을 쓰고 「정책 시작」. 키 없이 화면·제어 경로만 보려면 「모의 응답」을 켠다.

패널에는 Dream-1 에 실제로 보낸 320×176 사진, 상태(관절 rad, 집게 0~1), 지시문과, 돌려받은 관절 목표 48줄
그래프·응답 시간이 나온다 (`GET /api/dream/debug`). 받은 줄은 초당 20줄, 한 번에 30줄씩 실행하고 다시 묻는다.
카메라 프레임이 1초 넘게 끊기면 멈춘다. 호출마다 크레딧이 든다.

**확인 범위**: 모의 응답으로 화면과 제어 경로만 확인했다. 이 맥에 API 키가 없어 실제 Dream-1 호출은 대시보드에서
해 보지 못했다 (`dream1/` 의 시뮬레이션 실행 기록은 README 참고). 실물 팔에서는 손끝 점(TCP) 실측,
집게 0~1 ↔ 모터 각도 방향 확인이 먼저 필요하다.

## 구성

- `app/robot.py` — 드라이버(시뮬/RobStride) + 제어 루프 + 안전 규칙
- `app/server.py` — FastAPI (REST + WebSocket)
- `app/dream_bridge.py` — Dream-1 브리지, 카메라 프레임 입력, 입출력 디버그
- `static/index.html` — 대시보드 (3D 자세는 Seeed URDF 기구학으로 계산)
- `config/robot.yaml` — CAN, 조인트 한계, kp/kd, 속도

참고: [MIT 제어 위키](https://wiki.seeedstudio.com/rebot_arm_b601_rs_mit_control/) ·
[Quick Start](https://wiki.seeedstudio.com/rebot_b601_rs_getting_started/) ·
[rebot_control](https://github.com/LAN-GER/rebot_control) ·
[reBotArm_control_py](https://github.com/Seeed-Projects/reBotArm_control_py)
