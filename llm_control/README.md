# LLM 에이전트로 reBot 조종하기 (시뮬레이션)

Codex나 Claude가 탑뷰 사진을 보고 `look`, `move`, `grip` 같은 명령을 한 줄씩 골라 reBot B601-RS를 움직인다.
제어 코드를 새로 쓰지 않고 도구를 호출하는 방식(tool calling)이다.

**시뮬레이션만 움직인다. 실물 팔에는 연결되어 있지 않다.**

## 실행

macOS와 [uv](https://docs.astral.sh/uv/)가 필요하다. 다른 OS에서는 돌려 보지 않았다.

```bash
cd llm_control
./setup.sh
.venv/bin/mjpython sim/claude_drive.py serve      # 창을 띄워 둔다
```

다른 터미널에서 명령을 보낸다.

```bash
.venv/bin/python sim/claude_drive.py brief        # 명령 설명과 지난 시도에서 배운 점
.venv/bin/python sim/claude_drive.py look         # out/drive/view.png 를 연다
.venv/bin/python sim/claude_drive.py calib 209 414 209 65 494 414 494 65
.venv/bin/python sim/claude_drive.py grip 60 --note "블록보다 넓게 벌린다"
```

에이전트에게는 이렇게 시킨다: "`sim/claude_drive.py brief`를 읽고, 사진을 보며 블록 세 개를 같은 색 칸으로 옮겨. 정답이 나오는 `stop`은 마지막에만 써."

## 들어 있는 것

| 파일 | 하는 일 |
|---|---|
| `sim/claude_drive.py` | 시뮬레이션 창과 조종 명령 |
| `sim/pick_trial.py` | 블록과 스티커가 있는 장면, 코드만으로 집는 시험 |
| `sim/check_drive.py` | 무게 보정과 막힘 감지 점검(창 없음) |
| `harness/arm_setup.py` | 이 저장소 `config/`의 초기 자세, 관절 한계, kp/kd, 속도 상한을 읽음 |
| `harness/topview.py` | 스티커로 사진과 로봇 좌표를 맞추고 물건을 찾음 |
| `harness/pick.py` | 역기구학과 위에서 집기 |
| `harness/gravity_b601rs.py` | 팔 무게 보정 |
| `harness/watch.py` | 막힘 감지 |

## 실물에 옮기기 전에

- 현재 `app/robot.py`는 `send_mit`의 토크가 0이다. 시뮬레이션 계산으로는 손끝이 22~53mm 처지고, 무게 보정을 넣으면 약 2mm다. 시뮬레이션과 보정식이 같은 모델 값을 쓰므로 실물에서는 더 남는다.
- 관절 0점과 방향, 손끝 점(TCP), 그리퍼 모터 각과 손가락 거리의 관계는 실물에서 확인해야 한다.

## 출처

- 무게 보정: [inspect-robots-b601](https://github.com/kyeshmz/inspect-robots-b601) (MIT, 라이선스 문구는 파일 안에 있음). 이유 적기, 차이 알리기, 막힘 감지는 같은 프로젝트와 [Inspect Robots](https://github.com/robocurve/inspect-robots)의 방식을 참고했다.
- 팔 모델: [ReBot_Arm_DigitalTwin_RS](https://github.com/Yang-Ci/ReBot_Arm_DigitalTwin_RS). `setup.sh`가 받는다.
