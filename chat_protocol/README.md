# 다중 채팅방 메신저 — 프로토콜 및 통합 테스트

이 묶음은 서버와 클라이언트가 공통으로 사용할 프로토콜 모듈입니다. 소켓 연결, 사용자 등록 상태와 방 데이터, 화면 출력은 팀의 실제 서버·클라이언트에 연결합니다. Python 3.10 이상과 표준 라이브러리만 사용합니다.

## 바로 실행하기

프로젝트 폴더에서 실행합니다.

~~~bash
python3 -B -m unittest discover -s tests -v
# 또는
make check
~~~

팀 서버를 먼저 실행한 뒤 실제 포트로 아래를 실행합니다. 별도 클라이언트 프로그램 없이 테스트 스크립트가 TCP 클라이언트 세 개를 띄웁니다.

~~~bash
python3 -B smoke_chat.py --host 127.0.0.1 --port 6667
# 또는
make smoke PORT=6667
~~~

단위 테스트에는 실제 로컬 TCP 송수신 테스트가 포함됩니다. smoke 테스트는 이 문서의 응답 규칙이 적용된 팀 서버용입니다. 교수님 앞에서는 이 테스트에 더해 팀의 실제 클라이언트를 세 개 열어 화면에 표시되는 결과도 확인합니다.

## 팀이 맞춰야 할 통신 규칙

[RFC 2812](https://www.rfc-editor.org/rfc/rfc2812.html) §2.3의 줄 형식과 §3의 명령 일부를 채택했습니다. 숫자 응답은 §5를 참고합니다. 아래 내용은 이 과제에서 지원하는 범위이며, 범용 IRC 클라이언트와의 호환성을 가정하지 않습니다.

- TCP 위에서 UTF-8을 사용하고 줄마다 CRLF(\r\n)를 붙입니다. 한 줄은 접두부와 CRLF를 포함해 최대 512바이트입니다.
- 수신 바이트 버퍼는 연결마다 하나씩 둡니다. 한 줄이 완성된 뒤 UTF-8로 해석합니다. 빈 줄은 무시합니다. 잘못된 UTF-8, 줄 길이 초과, 잘못된 줄 구분은 해당 연결만 정리합니다.
- 닉네임은 ASCII 알파벳으로 시작하는 1~9글자입니다. 뒤에는 영문, 숫자, 밑줄, 하이픈을 쓸 수 있습니다. 방은 #으로 시작하고 # 뒤 첫 글자는 영문 또는 숫자입니다. 방 이름 전체는 최대 50글자입니다. ASCII 닉네임·방 이름의 대소문자 비교는 사용자·방 관리 쪽에서 통일합니다.
- 한 번에 한 방에 대한 JOIN/PART만 받되, 한 사용자가 여러 방에 들어갈 수 있습니다. 팀 프로그램에서는 방에 참여한 사람만 그 방에 글을 보낼 수 있습니다. 서버는 보내는 사람을 소켓에 연결된 등록 정보로 결정합니다.
- 완성된 줄의 명령 형식이 틀리면 모듈이 RequestError를 발생시킵니다. 중복 닉네임, 존재하지 않는 닉네임, 미등록 사용자 등은 서버가 현재 상태를 확인한 뒤 숫자 응답을 보냅니다.

| 요청 | 구현 범위 | 서버 응답 또는 알림 예시 |
|---|---|---|
| NICK alice / USER alice 0 * :Alice | 두 요청을 받아 최초 등록 | :chat.local 001 alice :Welcome alice!alice@chat.local |
| JOIN #study | 방 입장. 처음이면 생성 | :alice!alice@chat.local JOIN #study 를 해당 방에 전송(입장자 포함) |
| PART #study :bye | 방 퇴장. 사유 생략 가능 | :alice!alice@chat.local PART #study :bye 를 해당 방에 전송(퇴장자 포함) |
| PRIVMSG #study :안녕하세요 | 방 채팅 | :alice!alice@chat.local PRIVMSG #study :안녕하세요 를 같은 방의 다른 참여자에게 전송 |
| PRIVMSG bob :안녕하세요 | 귓속말. 다른 방에 있어도 가능 | :alice!alice@chat.local PRIVMSG bob :안녕하세요 를 bob에게만 전송 |
| LIST | 현재 공개 방 목록 | 방마다 :chat.local 322 alice #study 2 : 를 보내고 마지막에 :chat.local 323 alice :End of LIST |
| NAMES #study | 해당 방의 참가자 목록 | :chat.local 353 alice = #study :alice bob 을 보내고 마지막에 :chat.local 366 alice #study :End of NAMES list |
| QUIT :bye 또는 연결 종료 | 사용자 및 방 참여 정보 정리. 사유 생략 가능 | :alice!alice@chat.local QUIT :bye 를 공유 방의 다른 사용자에게 전송 |

정상 방 메시지를 보낼 때 보낸 사람 화면에는 클라이언트가 자체로 표시할 수 있습니다. 수신자가 여럿이어도 각 클라이언트에는 그 클라이언트의 TCP 연결로 보냅니다. 발신자 접두부 때문에 중계 시 512바이트를 초과할 수도 있습니다. 서버는 전달용 줄을 먼저 encode_line으로 검사하고, 초과하면 전달하지 않고 요청한 사용자에게 짧은 NOTICE 오류를 보냅니다. 이 경우 서버 연결은 유지합니다.

문법 오류 예시: 알 수 없는 명령은 421, NICK에 닉네임 누락은 431, 잘못된 닉네임 형식은 432, PRIVMSG의 본문 누락은 412입니다. 서버 상태 오류 예시: 닉네임 중복 433, 대상 없음 401, 미등록 사용자 451입니다. 합의된 문법 오류는 응답만 보내고 연결은 유지합니다.

## 담당자별 연결 방법

| 담당 | 가져다 쓸 것 |
|---|---|
| 서버 통신 | 연결마다 bytearray()를 만들고 feed_lines(buffer, chunk)로 완성된 줄을 순서대로 꺼냅니다. recv에서 b'' 또는 소켓 오류가 발생하면 해당 연결을 정리합니다. 스레드 구조라면 같은 소켓에 대한 전송은 큐 또는 잠금으로 순서를 보장합니다. |
| 사용자·채팅방 | 서버가 넘긴 Message.command와 Message.params를 보고 등록·입장·퇴장·메시지 수신자를 결정합니다. 응답을 format_message로 만들고, 소켓 전송은 서버 통신 쪽에 전달합니다. |
| 클라이언트 | 보내는 줄은 encode_line으로 인코딩합니다. 받은 데이터는 feed_lines로 나눈 다음 parse_message로 접두부, 숫자 응답, 본문 등을 해석합니다. |
| 프로토콜·검증 | 문법과 오류를 맞추고, 단위 테스트와 세 클라이언트 검증을 실행합니다. 최종 제출용 README에는 각자 작성한 코드 범위와 전체 서버·클라이언트 실행 방법을 적습니다. |

서버 수신 루프에 연결하는 예시입니다. send는 이미 인코딩한 데이터를 해당 연결의 전송 큐에 넘기는 함수, dispatch는 팀의 채팅방 처리 함수입니다.

~~~python
from protocol import FrameError, RequestError, encode_line
from protocol import feed_lines, format_request_error, parse_request

buffer = bytearray()  # 연결을 만들 때 한 번만 생성

try:
    while (chunk := conn.recv(4096)):
        for line in feed_lines(buffer, chunk):
            try:
                request = parse_request(line)
            except RequestError as error:
                reply = format_request_error("chat.local", session.nick or "*", error)
                send(conn, encode_line(reply))
                continue
            dispatch(session, request)
            if request.command == "QUIT":
                break
        else:
            continue
        break
except (FrameError, OSError):
    pass
finally:
    disconnect(session)  # 목록 정리와 소켓 종료. QUIT에서도 중복 정리하지 않도록 통일.
~~~

## 교수님께 보여드릴 검증 순서

1. A와 B는 공부방, C는 게임방에 들어갑니다. A가 보낸 공부방 채팅은 B만 받습니다.
2. A가 C에게 귓속말합니다. C만 받습니다.
3. C가 공부방에도 입장한 뒤 프로그램을 종료합니다. A·B의 방에서 C가 빠지고 두 사람의 채팅은 계속됩니다.
4. 분할 수신 테스트를 실행합니다. JOIN #stu까지 받았을 때는 버퍼에 보관하고, dy 뒤에 CRLF가 도착하면 JOIN #study가 한 번 실행되는 이유를 설명합니다.

제출 직전에는 메인 서버·클라이언트 코드, 전체 실행 명령, 팀 정보와 실제 역할을 포함한 ZIP을 새 폴더에 풀고 README만 보고 실행해 봅니다.
