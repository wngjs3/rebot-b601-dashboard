# Meta Ray-Ban Display 손동작 데모

안경 영상 9장을 보고 Astra 6.3이 손동작을 판정한다. `THUMBS_UP`이면 [팀 MCP](../rebot_moves/mcp_server.py)의 `robot_gesture(name="nod")`를, `WAVE`이면 `robot_gesture(name="wave")`를 한 번 호출한다. `NONE`이면 대기한다. 시뮬레이션 상태를 확인한 로컬 테스트 대시보드만 사용한다. 실물 로봇과 원격 PC에는 명령을 보내지 않는다.

## 가상 컵 전달

웹에서 안경 연결을 해제하고 **컵 전달 미리보기**를 누르면 카메라나 API 없이 3D 로봇이 주황색 컵을 다른 받침으로 옮긴다. 실제 컵의 위치나 물리적인 파지 여부는 계산하지 않는다.

안경 모드에서는 실제 컵을 검지로 가리키는 동작이 `POINT_CUP`으로 판정되면 안경과 앱에 확인 질문을 보낸다. 손을 내린 뒤 20초 안에 엄지척으로 확인하면 로컬 MCP의 시뮬레이션 전용 `handoff`가 실행된다. Astra가 반환한 컵 위치를 해당 프레임에 초록색으로 표시한다. 실제 머그컵 지목과 엄지척으로 시뮬레이션 전달 및 복귀를 확인했다. 실제 물체는 이동하지 않는다. 자동 감지 상태에서 손이 보이거나 움직임과 함께 손이 일부 감지되면 판정 비용이 발생할 수 있다.

## Wave Studio 웹앱

Mac에서 저장소 루트를 열고 아래 Python 전용 환경을 먼저 준비한다. 웹앱의 Three.js는 처음 한 번만 설치한다.

```sh
pnpm --dir wave_bridge/web install --frozen-lockfile
.wave-env/bin/python -Bu wave_bridge/studio.py
```

[Wave Studio](http://rebot-wave.localhost:8765)를 연다. 이 Mac에서는 저장소 루트의 `Wave Studio.command`로 시작할 수도 있다. 실행 환경에 `OPENAI_API_KEY`가 없으면 무료 미리보기만 동작한다. 키는 Mac 서버 환경에만 두고 브라우저나 iPhone에 입력하지 않는다.

- **인사 미리보기**와 **끄덕임 미리보기**는 카메라와 모델 호출 없이 로컬 MCP를 실행한다. 팀의 URDF와 STL 파일로 만든 3D 로봇이 테스트 대시보드의 여섯 관절 목표값을 따라 움직인다. 마우스로 회전·확대할 수 있다. 미리보기는 인식 횟수에 포함되지 않는다.
- **Meta 안경**은 아래 안내에 따라 설치한 앱을 사용한다. iPhone 한 대를 USB로 연결하고 Mac과 같은 Wi-Fi에 둔다. 웹에서 안경 연결 → iPhone 앱 열기를 선택하고 iPhone에서 **카메라 및 자동 감지 시작**을 한 번 누른다. 앱을 앞에 열어 두고 네 손가락을 접은 뒤 엄지를 위로 2초간 든다. 인사하려면 손을 펴고 좌우로 크게 2~3회 흔든다. 다음 동작 전에는 손을 화면 밖으로 잠시 내린다. 별도 감지 버튼은 없다. 앱에 ‘손 흔들기 / 엄지척’ 제목이 없다면 아래 최신 패치를 적용해 다시 빌드한다. iPhone이 자동 검색되지 않으면 서버에 `--iphone "$IPHONE_UDID"`를 전달한다. 네트워크 인터페이스가 en0이 아니면 `--host`에 Mac의 Wi-Fi IP를 지정한다.
- **웹캠**은 브라우저 카메라 권한을 허용한 후 인사 감지 시작을 누른다. 엄지척을 2초간 유지하거나 화면 앞에서 손을 두세 번 흔든다. 정면 카메라용 판정 지시문을 사용한다.
- 안경 영상에 손이 보이거나 움직임이 이어질 때 또는 웹캠 감지를 누를 때마다 사진 9장이 Astra에 전송되고 비용이 발생할 수 있다. 촬영에 동의한 사람만 화면에 담는다. 안경의 실시간 미리보기는 iPhone과 로컬 웹앱에 보인다. 암호화된 /preview-frame 경로로 최신 JPEG 한 장과 해당 장면의 손 관절 좌표를 전달하며 이 경로는 Astra를 호출하지 않는다. 최신 장면은 1초 후 만료된다. 판정용 9장은 최대 18초간 메모리에 보관한다. 판정한 컵의 위치는 해당 장면의 작은 화면에 따로 표시한다. 연속 녹화하지 않는다.
- iPhone의 Apple Vision이 손 한 개의 관절을 최대 21개까지 찾는다. 엄지는 노란색, 나머지는 민트색으로 표시한다. iPhone과 웹에서 실시간으로 표시한다. 손 좌표는 암호화해 Mac으로 전송하고 Astra에는 표시를 입히지 않은 JPEG와 지시문만 보낸다.
- 최근 9장 중 7장 이상에 손이 보이거나 40×32 밝기 영상에서 연속적인 움직임과 두 장 이상의 손이 포착되면 판정을 요청한다. 누가 내민 손인지와 동작의 의미는 Astra가 판단한다. 고개나 배경이 움직여도 API가 호출될 수 있다. 미감지 후 4초, 끄덕임 후 8초, 인사 후 16초 동안 다시 요청하지 않는다. 손이 연속으로 보였으면 약 0.8초간 화면에서 사라져야 다음 동작을 받는다. 앱이 백그라운드로 가면 전송을 멈춘다.
- 안경 수신 세션은 15분이다. 서버당 기본 한도는 100회다. 웹에서 사용 횟수 이상으로 한도를 변경할 수 있다(1~9999회). 변경해도 사용량은 유지되며 서버 재시작 시 기본값으로 돌아간다. iPhone 미리보기를 종료한 뒤 웹앱에서 연결을 해제한다. 서버는 Ctrl+C로 종료한다.

웹 화면은 Mac 내부 8765 포트에서만 제공한다. 안경 연결 시에만 LAN 18768 포트로 암호화된 요청을 받는다. 아래의 별도 CLI 수신기와 동시에 사용하지 않는다. `.wave-env/bin/python -B wave_bridge/check_studio.py`로 실제 API 호출 없이 암호화 수신, 고정 판정값, MCP 동작과 시작 자세 복귀를 확인할 수 있다.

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

## 안경으로 실행 (CLI)

아래 명령은 테스트 앱을 재실행한다. 기존 앱에서 진행 중인 녹화가 없고 Mac의 TCP 18768 포트가 비어 있는지 확인한다. Wi-Fi 인터페이스가 `en0`과 다르면 해당 인터페이스로 바꾼다.

```sh
.wave-env/bin/python -B -u wave_bridge/bridge.py --host "$(ipconfig getifaddr en0)" --iphone "$IPHONE_UDID" --relaunch-test
```

CLI 수신기는 수동 감지 방식이다. 자동 감지는 위의 Wave Studio 웹앱에서 실행한다.

1. iPhone에서 **Meta AI 연결**을 누르고 앱 등록을 승인한다. 이미 등록된 기기는 다음 단계로 넘어간다.
2. **안경 카메라 시작**을 누르고 카메라 접근을 허용한다. 미리보기가 표시되면 배경에 다른 사람이나 민감한 정보가 없는지 확인한다.
3. **인사 감지 시작**을 누르는 동시에 손바닥을 펴고 약 2초간 좌우로 두세 번 흔든다. 고개는 가만히 둔다. 로컬 네트워크 사용 요청이 뜨면 허용한다.
4. Mac에 `Astra gpt-6.3-astra WAVE`와 `MCP robot_gesture wave`가 표시되는지 확인한다. 종료하려면 미리보기를 닫고 Mac에서 Ctrl+C를 누른다.

버튼을 누를 때마다 iPhone이 JPEG 9장을 AES-GCM으로 암호화해 Mac으로 전송한다. Mac은 이미지와 판정 지시문을 OpenAI Responses API로 보낸다. API 키는 Mac에서만 사용한다. 수신기는 원본 프레임을 파일로 저장하지 않는다. 세션은 15분, 최대 10회 판정이며 인사 후 16초, 끄덕임 후 8초간 재호출을 제한한다.

## 확인 범위

- 기존 수동 모드에서 실제 안경의 앱 등록, 실시간 미리보기, Mac 수신, Astra의 `WAVE` 판정과 3D 로봇의 인사 및 복귀를 확인했다.
- 손과 팔을 그린 합성 영상 9장은 실제 Astra가 `THUMBS_UP`으로 판정했고 MCP가 `nod`를 실행한 뒤 처음 자세로 복귀했다.
- 엄지척 이모지 영상은 실제 Astra가 `NONE`으로 판정했다. 오버레이 표시는 같은 영상의 Apple Vision 좌표와 고정한 테스트 판정값으로 별도 확인했다. 실제 안경에서의 인식률과 장시간 연속 사용은 아직 검증하지 않았다.
- 실기기 자동 감지에서도 엄지척을 확인했다. 한 묶음 9장 중 마지막 6장에서 손 관절 21개가 감지됐고 웹 오버레이에는 엄지와 나머지 손가락이 구분되어 표시됐다. Astra가 `THUMBS_UP`을 반환한 뒤 팀 MCP가 3D 로봇을 한 번 끄덕이고 시작 자세로 복귀시켰다. 손이 잠깐만 보인 구간은 `NONE`으로 판정됐다.
