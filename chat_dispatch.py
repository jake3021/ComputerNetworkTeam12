"""Connect ChatManager to the team's protocol.py and transport callbacks.

on_message accepts a validated Message object from transport.py.
Each connection must provide send(line: str) and close(). send must encode
with protocol.encode_line and use its own per-connection send lock.
"""
from chat_protocol.protocol import (format_message, format_request_error,
                      encode_line, RequestError, FrameError)
from chat_manager import ChatManager

# ---------------------------------------------------------------
# 1. 서버 응답 설정 및 ChatManager 연결
# ---------------------------------------------------------------
# 서버가 생성하는 IRC 숫자 응답 및 NOTICE의 접두부
SERVER = 'chat.local'

# 통신 계층의 명령을 ChatManager에 전달하고 응답 메시지를 만들어 줌
class ChatDispatch:
    def __init__(self):
        self.manager = ChatManager()

    # ---------------------------------------------------------------
    # 2. 송신 공통 함수: 개별 전송, 브로드캐스트, 숫자 응답
    # ---------------------------------------------------------------
    # 실제 전송은 연결 객체에 맡기며 송신 오류가 발생하면 해당 연결을 닫음
    def _send(self, conn, line):
        try:
            conn.send(line)
        except (OSError, ConnectionError):
            conn.close()

    # 모든 수신자에게 전송하기 전에 줄 형식과 길이를 확인
    def _broadcast(self, targets, line):
        encode_line(line)  # validate before sending to any recipient
        for target in targets:
            self._send(target, line)

    # 서버 접두부와 수신 닉네임을 포함한 IRC 숫자 응답을 만들어 보냄
    def _reply(self, conn, code, nick, *params):
        self._send(conn, format_message(code, nick, *params, prefix=SERVER, trailing=True))

    # ---------------------------------------------------------------
    # 3. 명령 처리: NICK / USER / JOIN / PART / PRIVMSG / LIST / NAMES / QUIT
    # ---------------------------------------------------------------
    # transport.py에서 문법 검증을 마친 요청을 명령 종류에 따라 처리
    def on_message(self, conn, request):
        m = self.manager
        try:
            cmd, p = request.command, request.params
            # NICK 또는 USER를 처리하고 두 값이 모두 설정되면 001 환영 응답을 보냄
            if cmd in ('NICK', 'USER'):
                prefix = (m.set_nick(conn, p[0]) if cmd == 'NICK'
                          else m.set_user(conn, p[0]))
                if prefix:
                    self._reply(conn, '001', m.recipient_name(conn), f'Welcome {prefix}')
            # 방 입장 처리 후 입장자를 포함한 수신 대상에게 JOIN 알림을 보냄
            elif cmd == 'JOIN':
                prefix, room, targets = m.join_room(conn, p[0])
                self._broadcast(targets, format_message('JOIN', room, prefix=prefix))
            # 방 퇴장 처리 후 퇴장자와 기존 참여자에게 PART 알림을 보냄
            elif cmd == 'PART':
                prefix, room, targets = m.leave_room(conn, p[0])
                line = format_message('PART', room, *p[1:], prefix=prefix, trailing=len(p)==2)
                try:
                    encode_line(line)
                except FrameError:
                    # 서버 접두부 추가로 512바이트를 넘으면 퇴장 사유를 생략
                    line = format_message('PART', room, prefix=prefix)
                self._broadcast(targets, line)
            # 관리 모듈에서 전달 대상을 결정하고 실제 발신자 접두부를 붙여 중계
            elif cmd == 'PRIVMSG':
                prefix, target, targets = m.message_targets(conn, p[0])
                self._broadcast(targets, format_message('PRIVMSG', target, p[1], prefix=prefix, trailing=True))
            # 각 방의 이름과 인원수를 322로 전송하고 323으로 목록이 끝났음을 알림
            elif cmd == 'LIST':
                nick, rooms = m.get_rooms(conn)
                for room, count in rooms:
                    self._reply(conn, '322', nick, room, str(count), '')
                self._reply(conn, '323', nick, 'End of LIST')
            # 참여자 목록을 353 응답으로 보내며 마지막에 366 종료 응답을 보냄
            elif cmd == 'NAMES':
                nick, room, names = m.get_room_members(conn, p[0])
                # Split NAMES replies to respect the 512-byte limit
                # 한 줄에 들어갈 닉네임을 모아 접두부와 CRLF 포함 512바이트 제한을 확인
                batch = []
                for name in names:
                    candidate = ' '.join(batch + [name])
                    try:
                        encode_line(format_message('353', nick, '=', room, candidate, prefix=SERVER, trailing=True))
                    except FrameError:
                        # 다음 닉네임을 추가하면 제한을 초과하므로 이전 묶음부터 보냄
                        self._reply(conn, '353', nick, '=', room, ' '.join(batch))
                        batch = []
                    batch.append(name)
                # 마지막에 남은 닉네임 묶음도 보냄
                if batch:
                    self._reply(conn, '353', nick, '=', room, ' '.join(batch))
                self._reply(conn, '366', nick, room, 'End of NAMES list')
            # 사용자와 방 정보를 정리 실제 소켓 종료는 transport.py가 담당
            elif cmd == 'QUIT':
                self.on_disconnect(conn, p[0] if p else 'bye')
                # Transport closes the connection after QUIT
        # 상태 오류(미등록, 중복 닉네임 등)를 IRC 숫자 응답으로 변환
        except RequestError as exc:
            self._send(conn, format_request_error(SERVER, m.recipient_name(conn), exc))
        # 중계 메시지의 길이 또는 형식이 잘못되면 요청자에게 NOTICE를 보냄
        except FrameError:
            self._send(conn, format_message('NOTICE', m.recipient_name(conn), 'Message too long or invalid', prefix=SERVER, trailing=True))

    # ---------------------------------------------------------------
    # 4. 문법 오류 및 연결 종료 콜백
    # ---------------------------------------------------------------
    # 통신 계층에서 발견한 명령 문법 오류를 해당 사용자에게 전달하는 콜백
    def on_request_error(self, conn, error):
        self._send(conn, format_request_error(SERVER, self.manager.recipient_name(conn), error))

    # 정상 QUIT 또는 비정상 연결 종료 시 상태를 정리하는 콜백
    def on_disconnect(self, conn, reason='Connection closed'):
        prefix, targets = self.manager.remove_user(conn)
        # 등록 완료 사용자만 공유 방의 나머지 참여자에게 QUIT 알림을 보냄
        if prefix:
            line = format_message('QUIT', reason, prefix=prefix, trailing=True)
            try:
                encode_line(line)
            except FrameError:
                # 종료 사유가 너무 길면 짧은 기본 사유로 바꿔서 보냄
                line = format_message('QUIT', 'bye', prefix=prefix, trailing=True)
            self._broadcast(targets, line)
