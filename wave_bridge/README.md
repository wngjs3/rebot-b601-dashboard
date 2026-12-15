# Meta Ray-Ban Display 손 흔들기 데모

안경을 쓴 사람이 손을 흔들면 Astra 6.3이 연속 영상 9장을 보고 `WAVE` 또는 `NONE`을 반환한다. `WAVE`일 때만 팀의 [MCP 서버](../rebot_moves/mcp_server.py)에 `robot_gesture(name="wave")`를 한 번 요청한다. 이 브랜치의 수신기는 로컬 테스트 대시보드만 사용한다. 실물 로봇이나 원격 PC에 명령을 보내지 않는다.

## Mac에서 테스트

저장소 루트에서 전용 Python 환경을 만든다.

```sh
uv venv --python 3.12 .wave-env
uv pip install --python .wave-env/bin/python cryptography==51.0.1 pillow==13.0.0
.wave-env/bin/python -B wave_bridge/check.py
```

기본 검사는 모델 응답을 고정하고 암호화된 요청의 변조, 지연, 중복 거부와 MCP 호출, 시작 자세 복귀를 확인한다. 약 13초가 걸린다.

실제 Astra 판정까지 확인하려면 Mac의 환경 변수 `OPENAI_API_KEY`를 설정하고 아래 명령을 실행한다. 합성 손 그림 두 세트를 전송하며 API 비용이 발생할 수 있다.

```sh
.wave-env/bin/python -B wave_bridge/check.py --astra
```

## iPhone 앱 준비

[RaybanPT.patch](RaybanPT.patch)는 [rayban_pt 43242fc](https://github.com/Youngkwon-Lee/rayban_pt/tree/43242fc5fefb906e939ced7697aa3d6e889708ef)용 Debug 화면과 등록 콜백, 카메라 프레임 전달 코드를 담고 있다. 새 체크아웃에 한 번만 적용한다. 아래 명령은 대시보드 저장소 루트에서 실행한다.

```sh
git clone https://github.com/Youngkwon-Lee/rayban_pt.git ../rayban_pt
git -C ../rayban_pt switch -c wave-demo 43242fc5fefb906e939ced7697aa3d6e889708ef
git -C ../rayban_pt apply --check "$PWD/wave_bridge/RaybanPT.patch"
git -C ../rayban_pt apply "$PWD/wave_bridge/RaybanPT.patch"
open ../rayban_pt/RaybanPT/RaybanPT.xcodeproj
```

1. Xcode에서 본인의 서명과 Meta 앱 설정을 확인하고 `RaybanPT` Debug 빌드를 실제 iPhone에 설치한다. 수신기는 번들 ID `yk.RaybanPT`를 사용한다. 다른 ID로 서명했다면 `bridge.py`의 실행 대상도 일치시킨다.
2. Meta AI에서 안경을 연결한다. 인증된 개발자 계정으로 개발자 모드를 켜고 안경에 DAT SDK를 설치한다. [Meta 인증 안내](https://wearables.developer.meta.com/docs/develop/verification)
3. Mac과 iPhone을 서로 통신할 수 있는 같은 네트워크에 연결한다. iPhone은 USB로도 연결한다. `xcrun devicectl list devices`에서 해당 기기의 식별자를 확인해 `IPHONE_UDID` 환경 변수에 설정한다.
4. Mac에 libimobiledevice의 `ideviceinfo`가 있으면 수신기가 USB로 기기 간 시계 차이를 측정한다. 기기 시각은 변경하지 않는다. 측정할 수 없을 때는 보정 없이 요청 시각을 검사한다.

## 안경으로 실행

아래 명령은 테스트 앱을 재실행한다. 기존 앱에서 진행 중인 녹화가 없고 Mac의 TCP 18768 포트가 비어 있는지 확인한다. Wi-Fi 인터페이스가 `en0`과 다르면 해당 인터페이스로 바꾼다.

```sh
.wave-env/bin/python -B -u wave_bridge/bridge.py --host "$(ipconfig getifaddr en0)" --iphone "$IPHONE_UDID" --relaunch-test
```

1. iPhone에서 **Meta AI 연결**을 누르고 앱 등록을 승인한다. 이미 등록된 기기는 다음 단계로 넘어간다.
2. **안경 카메라 시작**을 누르고 카메라 접근을 허용한다. 미리보기가 표시되면 배경에 다른 사람이나 민감한 정보가 없는지 확인한다.
3. **인사 감지 시작**을 누르는 동시에 손바닥을 펴고 약 2초간 좌우로 두세 번 흔든다. 고개는 가만히 둔다. 로컬 네트워크 사용 요청이 뜨면 허용한다.
4. Mac에 `Astra gpt-6.3-astra WAVE`와 `MCP robot_gesture wave`가 표시되는지 확인한다. 종료하려면 미리보기를 닫고 Mac에서 Ctrl+C를 누른다.

버튼을 누를 때마다 iPhone이 JPEG 9장을 AES-GCM으로 암호화해 Mac으로 전송한다. Mac은 이미지와 판정 지시문을 OpenAI Responses API로 보낸다. API 키는 Mac에서만 사용한다. 수신기는 원본 프레임을 파일로 저장하지 않는다. 세션은 15분, 최대 10회 판정이며 인사 후 16초간 재호출을 제한한다.

## 확인 범위

실제 Meta Ray-Ban Display에서 앱 등록, 실시간 미리보기, Mac 수신, Astra의 `WAVE` 판정과 테스트 로봇의 인사 및 복귀를 확인했다. 후속 시도 중 스트림 오류가 한 번 발생해 장시간 연속 사용은 미검증이다.
