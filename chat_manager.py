# Team 12
# 작성: 김명렬, 24010272
# 담당: 사용자 및 채팅방 관리 전반

from threading import RLock
from dataclasses import dataclass
from chat_protocol.protocol import RequestError

# ---------------------------------------------------------------
# 1. 사용자 정보: 닉네임, USER 등록 상태 및 IRC 접두부
# ---------------------------------------------------------------
# 사용자 한 명의 등록 정보를 저장하는 데이터 클래스
@dataclass
class User:
    nick: str = ''
    username: str = ''

    # NICK과 USER가 모두 설정되어야 등록 완료
    @property
    def registered(self):
        return bool(self.nick and self.username)

    # 서버가 중계할 IRC 메시지의 발신자 접두부를 만들어 줌
    @property
    def prefix(self):
        return f'{self.nick}!{self.username}@chat.local'

# ---------------------------------------------------------------
# 2. 공유 자료구조: 연결별 사용자, 방별 참여자, RLock
# ---------------------------------------------------------------
# 사용자와 채팅방의 상태만 관리하며 실제 소켓 송신은 transport.py 쪽에서 담당
class ChatManager:
    def __init__(self):
        # 연결 객체를 키로 사용자 정보를 관리하고, 방 이름을 키로 참여자 집합을 관리한다
        self.users = {}  # connection -> User
        self.rooms = {}  # lowercase channel -> set of connections
        # 여러 클라이언트 스레드가 공유 자료구조에 동시에 접근할 때 Lock으로 보호
        self.lock = RLock()

    # ---------------------------------------------------------------
    # 3. 사용자 조회 및 등록 여부 확인
    # ---------------------------------------------------------------
    # 숫자 응답을 받을 닉네임을 가져옴 (아직 닉네임이 없으면 *)
    def recipient_name(self, conn):
        with self.lock:
            user = self.users.get(conn)
            return user.nick if user and user.nick else '*'

    # 등록 여부를 검사하는 내부 함수. 호출하는 함수에서 이미 Lock을 잡고 있음
    def _registered(self, conn):
        user = self.users.get(conn)
        if user is None or not user.registered:
            raise RequestError('451', 'You have not registered')
        return user

    # ---------------------------------------------------------------
    # 4. 사용자 등록: NICK / USER 및 중복 검사
    # ---------------------------------------------------------------
    # NICK 처리: 연결별 사용자 객체를 만들고 닉네임을 미리 예약해 둠
    def set_nick(self, conn, nick):
        with self.lock:
            user = self.users.setdefault(conn, User())
            # 등록이 완료된 사용자의 닉네임 변경은 지원하지 않음
            if user.registered:
                raise RequestError('462', 'Nickname changes are not supported')
            # 자기 연결을 제외한 모든 사용자의 닉네임을 대소문자 구분 없이 비교 (alice와 ALICE는 같은 닉네임)
            if any(c != conn and u.nick.lower() == nick.lower() for c, u in self.users.items()):
                raise RequestError('433', 'Nickname is already in use', nick)
            # 닉네임을 저장한다. USER까지 설정되어 있으면 접두부를 반환
            user.nick = nick
            return user.prefix if user.registered else None

    # USER 처리: 사용자 이름을 설정하며 이미 설정된 USER 요청은 거절
    def set_user(self, conn, username):
        with self.lock:
            user = self.users.setdefault(conn, User())
            if user.username:
                raise RequestError('462', 'Already registered USER')
            # NICK까지 설정되어 있으면 접두부를 반환하고, 아니면 None을 반환
            user.username = username
            return user.prefix if user.registered else None

    # ---------------------------------------------------------------
    # 5. 채팅방 관리: JOIN / PART
    # ---------------------------------------------------------------
    # JOIN 처리: 방이 없으면 생성하고, 존재하면 기존 방에 입장
    def join_room(self, conn, room):
        with self.lock:
            user = self._registered(conn)
            room = room.lower()
            # 방 이름을 소문자로 통일하고 집합으로 참여자를 관리 (set이라 중복 입장 방지 가능)
            members = self.rooms.setdefault(room, set())
            # JOIN에서 이미 참여 중이면 인원 변경 없이 요청자에게만 입장 확인만 보내도록 함
            if conn in members:
                return user.prefix, room, [conn]
            # 입장자를 추가한 뒤 잠금 내부에서 수신자 목록을 복사해 둠 → 실제 송신은 Lock을 푼 뒤에
            members.add(conn)
            return user.prefix, room, list(members)

    # PART 처리: 방 존재 여부와 참여 여부를 확인한 후 퇴장 처리
    def leave_room(self, conn, room):
        with self.lock:
            user = self._registered(conn)
            room = room.lower()
            members = self.rooms.get(room)
            if members is None:
                raise RequestError('403', 'No such channel', room)
            if conn not in members:
                raise RequestError('442', 'You are not on that channel', room)
            # 퇴장자 자신도 PART 알림을 받아야 하므로 제거하기 전에 수신자 목록을 미리 복사해 둠
            recipients = list(members)
            members.remove(conn)
            # 참여자가 없는 방은 삭제
            if not members:
                del self.rooms[room]
            return user.prefix, room, recipients

    # ---------------------------------------------------------------
    # 6. 메시지 전달 대상 결정: 방 채팅 / 귓속말
    # ---------------------------------------------------------------
    # PRIVMSG 처리: 채팅방 메시지와 개인 귓속말의 누구에게 보낼지 결정
    def message_targets(self, conn, target):
        with self.lock:
            user = self._registered(conn)
            # '#'으로 시작하면 채팅방 메시지로 처리
            if target.startswith('#'):
                room = target.lower()
                members = self.rooms.get(room)
                if members is None or conn not in members:
                    raise RequestError('404', 'Cannot send to channel', room)
                # 발신자를 제외한 같은 방 참여자에게만 메시지 전달 (보낸 사람 화면에는 클라이언트가 직접 표시)
                return user.prefix, room, [c for c in members if c != conn]
            # 귓속말은 방 참여 여부와 무관하게 등록된 닉네임으로 상대방을 찾음
            for c, other in self.users.items():
                if other.registered and other.nick.lower() == target.lower():
                    return user.prefix, other.nick, [c]
            raise RequestError('401', 'No such nick', target)

    # ---------------------------------------------------------------
    # 7. 채팅방 및 참여자 목록 조회: LIST / NAMES
    # ---------------------------------------------------------------
    # LIST 처리: 방 이름순으로 정렬된 방 목록과 각 참여자 수를 반환
    def get_rooms(self, conn):
        with self.lock:
            user = self._registered(conn)
            return user.nick, [(r, len(m)) for r, m in sorted(self.rooms.items())]

    # NAMES 처리: 참여자의 닉네임을 정렬하여 반환 (없는 방이면 빈 목록)
    def get_room_members(self, conn, room):
        with self.lock:
            user = self._registered(conn)
            room = room.lower()
            return user.nick, room, sorted(self.users[c].nick for c in self.rooms.get(room, set()))

    # ---------------------------------------------------------------
    # 8. 연결 종료: 사용자 삭제 및 모든 방 정리
    # ---------------------------------------------------------------
    # QUIT 또는 연결 종료 시 사용자 정보 및 모든 방 참여 정보를 정리
    def remove_user(self, conn):
        with self.lock:
            user = self.users.pop(conn, None)
            # 이미 정리된 연결이면 아무 작업도 하지 않아 그냥 반환 (중복 종료 방지)
            if user is None:
                return None, []
            # 여러 방을 공유한 사용자에게 QUIT 알림이 중복되지 않도록 set 사용 (같은 사람에게 두 번 보내지 않도록)
            recipients = set()
            # 반복 중 빈 방을 삭제할 수 있도록 방 이름 목록을 먼저 복사해 둠
            for room in list(self.rooms):
                members = self.rooms[room]
                if conn in members:
                    members.remove(conn)
                    # 해당 방에 남은 사용자를 종료 알림 수신 대상에 추가
                    recipients.update(members)
                    # 마지막 참여자가 나간 방은 삭제
                    if not members:
                        del self.rooms[room]
            # 등록을 완료한 사용자만 QUIT 알림에 사용할 접두부를 반환
            return (user.prefix if user.registered else None), list(recipients)
