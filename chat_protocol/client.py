"""
Team 12 | client.py | 작성: 김정현, 24012357
다중 채팅방 메신저 클라이언트 (RFC 2812 일부, 팀 protocol.py 사용)

실행: python3 client.py <서버IP> <포트> <닉네임>
예시: python3 client.py 127.0.0.1 6667 alice
닉네임: 영문으로 시작, 1~9글자 (영문, 숫자, _, -)
"""
import os
import socket
import sys
import threading

from protocol import FrameError, encode_line, feed_lines, parse_message

my_nick = None
joined = []              # 내가 들어가 있는 방들 (여러 방 동시 참여 가능)
current = None           # 그냥 입력했을 때 메시지를 보낼 방

registration_done = threading.Event() # 서버의 등록 결과를 받았는지 여부
registration_success = False          # 사용자 등록 처리 성공 여부

# ---------------------------------------------------------------
# 1. 보내기: encode_line이 UTF-8 변환 + \r\n 붙이기 + 512바이트 검사를 해줌
# ---------------------------------------------------------------
def send_line(sock, line):
    try:
        sock.sendall(encode_line(line))
    except FrameError:
        print("!!! 메시지가 너무 깁니다 (한 줄 최대 512바이트)")


# ---------------------------------------------------------------
# 2. 받은 메시지 하나를 화면에 보기 좋게 출력
#    msg.prefix  = 보낸 쪽 ("alice!alice@chat.local" 또는 "chat.local")
#    msg.command = 명령어나 숫자 응답 ("PRIVMSG", "001", "433" ...)
#    msg.params  = 인자들, 마지막이 본문
# ---------------------------------------------------------------
def show(msg):
    global current, registration_success
    who = (msg.prefix or "").split("!")[0]       # "alice!alice@chat.local" → "alice"
    cmd, p = msg.command, msg.params

    if cmd == "PRIVMSG":
        if p[0].startswith("#"):
            print(f"[{p[0]}] {who}: {p[-1]}")
        else:
            print(f"(귓속말) {who}: {p[-1]}")
    elif cmd == "JOIN":
        if who == my_nick:                       # 서버가 내 입장을 확인해 줌
            if p[0] not in joined:
                joined.append(p[0])
            current = p[0]
            print(f"*** {p[0]} 방에 들어왔습니다 (현재 방: {current})")
        else:
            print(f"*** {who}님이 {p[0]}에 들어왔습니다")
    elif cmd == "PART":
        if who == my_nick:
            if p[0] in joined:
                joined.remove(p[0])
            if current == p[0]:
                current = joined[-1] if joined else None
            print(f"*** {p[0]} 방에서 나왔습니다 (현재 방: {current or '없음'})")
        else:
            print(f"*** {who}님이 {p[0]}에서 나갔습니다")
    elif cmd == "QUIT":
        print(f"*** {who}님이 접속을 종료했습니다")
    elif cmd == "001":
        print(f"*** {p[-1]}", flush=True)

        registration_success = True
        registration_done.set()
    elif cmd == "322":                           # LIST 결과: 방 이름, 인원
        print(f"  {p[1]} ({p[2]}명)")
    elif cmd == "323":
        print("  (방 목록 끝)")
    elif cmd == "353":                           # NAMES 결과: 방 멤버
        print(f"  {p[-2]} 멤버: {p[-1]}")
    elif cmd in ("321", "366"):                  # 목록 시작/끝 표시는 생략
        pass
    elif cmd in ("431", "432", "433"):
        print(
            f"!!! 닉네임 오류 {cmd}: {p[-1]}"
            " → 다른 닉네임으로 다시 실행하세요",
            flush=True
        )

        if not registration_done.is_set():
            registration_success = False
            registration_done.set()
    elif cmd.isdigit() and int(cmd) >= 400:      # 그 밖의 오류 응답
        print(f"!!! 오류 {cmd}: {p[-1]}")
    else:                                        # NOTICE 등 나머지
        print(f"[서버] {' '.join(p)}")


# ---------------------------------------------------------------
# 3. 수신 스레드: 입력을 기다리는 동안에도 메시지가 바로 보이게 따로 실행
# ---------------------------------------------------------------
def receive_loop(sock):
    buffer = bytearray()                         # 받다 만 데이터를 모아두는 곳
    try:
        while True:
            chunk = sock.recv(4096)
            if not chunk:                        # b'' = 서버가 연결을 끊음
                print("\n*** 서버와 연결이 끊어졌습니다")
                break
            # TCP는 메시지 경계가 없는 스트림 → 반 줄이나 여러 줄이 한꺼번에 올 수 있음
            # feed_lines가 버퍼에 모았다가 \r\n 단위로 완성된 줄만 꺼내줌
            for line in feed_lines(buffer, chunk):
                try:
                    show(parse_message(line))
                except ValueError:
                    print(f"[알 수 없는 메시지] {line}")
    except (OSError, FrameError):
        pass
    os._exit(0)                                  # 입력 대기 중인 메인까지 프로그램 전체 종료


# ---------------------------------------------------------------
# 4. 사용자 입력 → 서버로 보낼 명령어 한 줄 (보낼 게 없으면 None)
# ---------------------------------------------------------------
HELP = """명령어:
  /join #방이름       방 들어가기 (없으면 생성) / 이미 들어간 방이면 현재 방 바꾸기
  /part              현재 방 나가기
  /msg 닉네임 내용     귓속말
  /list              방 목록
  /names             현재 방 멤버
  /rooms             내가 들어간 방 목록
  /quit              종료
  그냥 입력           현재 방에 메시지 보내기"""


def to_request(text):
    global current
    if not text.startswith("/"):
        if current is None:
            print("먼저 /join #방이름 으로 방에 들어가세요")
            return None
        print(f"[{current}] 나: {text}")         # 서버는 보낸 사람에게 다시 안 보내줌 → 직접 표시
        return f"PRIVMSG {current} :{text}"

    parts = text.split(" ", 2)
    cmd = parts[0].lower()
    if cmd == "/join" and len(parts) >= 2:
        room = parts[1] if parts[1].startswith("#") else "#" + parts[1]
        if room in joined:                       # 이미 들어간 방이면 현재 방만 바꿈
            current = room
            print(f"*** 현재 방: {current}")
            return None
        return f"JOIN {room}"
    if cmd == "/part":
        return f"PART {current} :bye" if current else print("들어간 방이 없습니다")
    if cmd == "/msg" and len(parts) == 3:
        print(f"(귓속말 → {parts[1]}) 나: {parts[2]}")
        return f"PRIVMSG {parts[1]} :{parts[2]}"
    if cmd == "/list":
        return "LIST"
    if cmd == "/names":
        return f"NAMES {current}" if current else print("들어간 방이 없습니다")
    if cmd == "/rooms":
        print(f"*** 참여 중: {', '.join(joined) or '없음'} / 현재 방: {current or '없음'}")
        return None
    if cmd == "/quit":
        return "QUIT :bye"
    print(HELP)
    return None


# ---------------------------------------------------------------
# 5. 메인: 연결 → 등록(NICK, USER) → 수신 스레드 시작 → 입력 반복
# ---------------------------------------------------------------
def main():
    global my_nick
    if len(sys.argv) != 4:
        print("사용법: python3 client.py <서버IP> <포트> <닉네임>")
        sys.exit(1)
    host, port, my_nick = sys.argv[1], int(sys.argv[2]), sys.argv[3]

    # TCP 소켓을 만들고 서버에 연결 (connect 때 3-way handshake)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.connect((host, port))
    except OSError as e:
        print(f"서버에 연결할 수 없습니다: {e}")
        sys.exit(1)

    # 등록 절차: NICK과 USER를 보내면 서버가 001(환영)으로 답함 (RFC 2812 3.1절)
    send_line(sock, f"NICK {my_nick}")
    send_line(sock, f"USER {my_nick} 0 * :{my_nick}")

    # 받기는 스레드에서, 입력은 메인에서 → 동시에 처리
    # (윈도우는 select로 키보드를 감시할 수 없어서 스레드 방식 사용)
    
    # 수신 스레드 시작
    threading.Thread(
        target=receive_loop,
        args=(sock,),
        daemon=True
    ).start()

    # 등록 결과가 올 때까지 최대 5초 대기
    if not registration_done.wait(timeout=5):
        print("서버의 등록 응답이 없습니다.")
        sock.close()
        return

    # 등록 실패 시 종료
    if not registration_success:
        sock.close()
        return

    # 등록 성공 시에만 도움말 출력
    print(HELP, flush=True)


    while True:
        try:
            text = input().strip()
        except (EOFError, KeyboardInterrupt):    # Ctrl+D, Ctrl+C
            text = "/quit"
        if not text:
            continue
        line = to_request(text)
        if line is None:
            continue
        try:
            send_line(sock, line)
        except OSError:
            print("*** 서버와 연결이 끊어졌습니다")
            break
        if line.startswith("QUIT"):
            break
    sock.close()


if __name__ == "__main__":
    main()
