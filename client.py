"""
Team 12 | client.py | 작성: 김정현, 24012357
다중 채팅방 메신저 클라이언트 (팀 서버 규칙: TCP + UTF-8 JSON 한 줄, 끝은 \n)

실행: python3 client.py <서버IP> <포트> <닉네임>
예시: python3 client.py 127.0.0.1 5000 alice
"""
import json
import os
import socket
import sys
import threading

MAX_FRAME_BYTES = 64 * 1024   # 서버(transport.py)와 같은 최대 메시지 크기

my_nick = None
joined = []                   # 내가 들어가 있는 방들 (여러 방 동시 참여 가능)
current = None                # 그냥 입력했을 때 메시지를 보낼 방


# ---------------------------------------------------------------
# 1. 보내기: 딕셔너리 → JSON 문자열 → UTF-8 바이트, 끝에 \n 붙여 전송
# ---------------------------------------------------------------
def send_json(sock, message):
    frame = json.dumps(message, ensure_ascii=False).encode("utf-8")
    if len(frame) > MAX_FRAME_BYTES:
        print("!!! 메시지가 너무 깁니다")
        return
    sock.sendall(frame + b"\n")


# ---------------------------------------------------------------
# 2. 받은 JSON 메시지 하나를 화면에 보기 좋게 출력 ("type"으로 종류 구분)
# ---------------------------------------------------------------
def show(msg):
    global current
    kind = msg.get("type")

    if kind == "chat":                               # 방 채팅
        print(f"[#{msg.get('room')}] {msg.get('from')}: {msg.get('text')}")
    elif kind == "whisper":                          # 귓속말
        print(f"(귓속말) {msg.get('from')}: {msg.get('text')}")
    elif kind == "joined":                           # 누군가 방에 들어옴
        room, nick = msg.get("room"), msg.get("nick")
        if nick == my_nick:                          # 나 자신이면 현재 방으로 설정
            if room not in joined:
                joined.append(room)
            current = room
            print(f"*** #{room} 방에 들어왔습니다 (현재 방: #{current})")
        else:
            print(f"*** {nick}님이 #{room}에 들어왔습니다")
    elif kind == "left":                             # 누군가 방에서 나감
        room, nick = msg.get("room"), msg.get("nick")
        if nick == my_nick:
            if room in joined:
                joined.remove(room)
            if current == room:
                current = joined[-1] if joined else None
            print(f"*** #{room} 방에서 나왔습니다 (현재 방: {'#' + current if current else '없음'})")
        else:
            print(f"*** {nick}님이 #{room}에서 나갔습니다")
    elif kind == "user_quit":                        # 누군가 접속 종료
        print(f"*** {msg.get('nick')}님이 접속을 종료했습니다")
    elif kind == "room_list":                        # 방 목록
        rooms = msg.get("rooms", [])
        print("  방 목록: " + (", ".join(f"#{r['name']}({r['count']}명)" for r in rooms) or "없음"))
    elif kind == "names":                            # 방 멤버 목록
        print(f"  #{msg.get('room')} 멤버: {', '.join(msg.get('users', []))}")
    elif kind in ("welcome", "login_ok", "info"):    # 서버 안내
        print(f"*** {msg.get('message', '')}")
    elif kind == "error":                            # 서버가 보낸 오류
        print(f"!!! 오류: {msg.get('message')}")
    else:                                            # 아직 약속 안 된 형식은 그대로 출력
        print(f"[서버] {json.dumps(msg, ensure_ascii=False)}")


# ---------------------------------------------------------------
# 3. 수신 스레드: 입력을 기다리는 동안에도 메시지가 바로 보이게 따로 실행
# ---------------------------------------------------------------
def receive_loop(sock):
    pending = bytearray()                            # 받다 만 데이터를 모아두는 곳
    try:
        while True:
            chunk = sock.recv(4096)
            if not chunk:                            # b'' = 서버가 연결을 끊음
                print("\n*** 서버와 연결이 끊어졌습니다")
                break
            # TCP는 메시지 경계가 없는 스트림 → 반 줄이나 여러 줄이 한꺼번에 올 수 있음
            # 버퍼에 모아두고 \n이 나올 때마다 완성된 메시지 하나씩 꺼냄
            pending.extend(chunk)
            while (end := pending.find(b"\n")) >= 0:
                frame = bytes(pending[:end])
                del pending[: end + 1]
                if not frame:
                    continue
                try:
                    show(json.loads(frame.decode("utf-8")))
                except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
                    print(f"[알 수 없는 메시지] {frame!r}")
    except OSError:
        pass
    os._exit(0)                                      # 입력 대기 중인 메인까지 프로그램 전체 종료


# ---------------------------------------------------------------
# 4. 사용자 입력 → 서버로 보낼 JSON 딕셔너리 (보낼 게 없으면 None)
# ---------------------------------------------------------------
HELP = """명령어:
  /join 방이름        방 들어가기 (없으면 생성) / 이미 들어간 방이면 현재 방 바꾸기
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
            print("먼저 /join 방이름 으로 방에 들어가세요")
            return None
        print(f"[#{current}] 나: {text}")             # 보낸 사람 화면에는 직접 표시
        return {"type": "chat", "room": current, "text": text}

    parts = text.split(" ", 2)
    cmd = parts[0].lower()
    if cmd == "/join" and len(parts) >= 2:
        room = parts[1].lstrip("#")                  # "#study"로 입력해도 "study"로 통일
        if room in joined:                           # 이미 들어간 방이면 현재 방만 바꿈
            current = room
            print(f"*** 현재 방: #{current}")
            return None
        return {"type": "join", "room": room}
    if cmd == "/part":
        if current is None:
            print("들어간 방이 없습니다")
            return None
        return {"type": "leave", "room": current}
    if cmd == "/msg" and len(parts) == 3:
        print(f"(귓속말 → {parts[1]}) 나: {parts[2]}")
        return {"type": "whisper", "to": parts[1], "text": parts[2]}
    if cmd == "/list":
        return {"type": "list"}
    if cmd == "/names":
        if current is None:
            print("들어간 방이 없습니다")
            return None
        return {"type": "names", "room": current}
    if cmd == "/rooms":
        print(f"*** 참여 중: {', '.join('#' + r for r in joined) or '없음'} / 현재 방: {'#' + current if current else '없음'}")
        return None
    if cmd == "/quit":
        return {"type": "quit"}
    print(HELP)
    return None


# ---------------------------------------------------------------
# 5. 메인: 연결 → 로그인 메시지 전송 → 수신 스레드 시작 → 입력 반복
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

    send_json(sock, {"type": "login", "nick": my_nick})   # 접속하자마자 닉네임 등록

    # 받기는 스레드에서, 입력은 메인에서 → 동시에 처리
    # (윈도우는 select로 키보드를 감시할 수 없어서 스레드 방식 사용)
    threading.Thread(target=receive_loop, args=(sock,), daemon=True).start()
    print(HELP)

    while True:
        try:
            text = input().strip()
        except (EOFError, KeyboardInterrupt):        # Ctrl+D, Ctrl+C
            text = "/quit"
        if not text:
            continue
        request = to_request(text)
        if request is None:
            continue
        try:
            send_json(sock, request)
        except OSError:
            print("*** 서버와 연결이 끊어졌습니다")
            break
        if request["type"] == "quit":
            break
    sock.close()


if __name__ == "__main__":
    main()
