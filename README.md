# 다중 채팅방 프로젝트: 서버 통신 계층

## 팀원 및 역할

제출 전에 `TODO`를 실제 이름으로 바꾸고 담당 내용을 확인하세요.

| 팀원 | 담당 내용 |
| --- | --- |
| TODO: 본인 이름 | TCP 서버, 동시접속, 연결별 수신·송신 잠금, 연결 종료 처리 (`transport.py`) |
| TODO | 사용자 및 채팅방 관리 |
| TODO | 클라이언트 구현 |
| TODO | RFC 2812 기반 명령 형식 및 통합 검증 (`chat_protocol/`) |

## 실행 환경

Python 3.10 이상, 표준 라이브러리만 사용합니다. `transport.py`는 팀의 `chat_protocol/protocol.py`에 의존하므로 두 파일을 같은 프로젝트 저장소에 두어야 합니다.

```sh
python demo_server.py --host 127.0.0.1 --port 5000
python -m unittest -v test_transport.py
```

`demo_server.py`는 명령을 받으면 `NOTICE`로 확인하는 **통신 계층 예제**입니다. 사용자 등록과 채팅방 기능은 담당 팀원의 모듈을 연결해야 합니다.

## 팀원 간 통신 규칙

서버는 TCP 위에서 팀의 RFC 2812 일부 구현을 사용합니다. 명령은 UTF-8로 인코딩한 한 줄이며 CRLF(`\r\n`)로 끝납니다. 접두부와 CRLF를 포함해 최대 512바이트입니다. `chat_protocol.protocol.feed_lines`가 TCP의 분할·합쳐진 수신을 처리하고, `parse_request`가 완성된 명령을 검사합니다.

`TcpChatServer(host, port, on_message, on_connect=None, on_disconnect=None, on_request_error=None)`를 생성하고 `start()`를 호출합니다. `on_message(client, message)`는 검증된 `Message` 객체를 받으며 `message.command`, `message.params`를 사용합니다. 응답은 `client.send(IRC_한_줄)`로 보내고, 이 함수가 CRLF를 붙여 전송합니다. 종료 시 `stop()`을 호출합니다.

명령 문법 오류(`RequestError`)는 기본적으로 IRC 숫자 오류 응답을 보낸 뒤 연결을 유지합니다. 등록된 닉네임을 오류 응답에 넣으려면 `on_request_error` 콜백을 제공하세요. 잘못된 줄 형식(`FrameError`)은 해당 클라이언트 연결을 종료합니다. `QUIT` 명령은 콜백을 실행한 뒤 연결을 종료합니다.

클라이언트마다 수신 스레드가 하나씩 실행되므로 콜백도 동시에 실행됩니다. 공유하는 사용자·방 자료구조는 별도 잠금으로 보호하세요. 수신자 목록은 잠금 안에서 복사하고, 잠금을 푼 뒤 각 소켓으로 전송하세요.

## 데스크톱 GUI 클라이언트

Python의 Tkinter가 필요합니다. 먼저 서버를 실행하고, 다른 터미널에서 GUI를 실행합니다. GUI 창에서 닉네임을 입력한 뒤 **연결**을 누르세요. 각 사용자는 GUI를 한 번씩 실행합니다.

```sh
python -B server.py --host 127.0.0.1 --port 5000
python -B gui_client.py --host 127.0.0.1 --port 5000
```

왼쪽에서 채팅방 입장·이동·퇴장과 전체 방 목록을 사용할 수 있습니다. 가운데에서 채팅을 보내고, 오른쪽에서 참여자 목록을 확인합니다. 참여자를 선택한 뒤 **귓속말 열기**를 누르면 기존 `PRIVMSG 닉네임 :내용` 기능을 사용합니다. Tkinter 설치 확인은 `python -m tkinter`로 할 수 있습니다. 제출 전에 `gui_client.py`의 담당자 이름 `TODO`를 실제 이름으로 바꾸세요.
