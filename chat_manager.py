# Team 12
# 작성: 김명렬, 24010272
# 담당: 사용자 및 채팅방 관리 전반

from threading import RLock
from dataclasses import dataclass
from chat_protocol.protocol import RequestError

@dataclass
class User:
    nick: str = ''
    username: str = ''

    @property
    def registered(self):
        return bool(self.nick and self.username)

    @property
    def prefix(self):
        return f'{self.nick}!{self.username}@chat.local'

class ChatManager:
    def __init__(self):
        self.users = {}  # connection -> User
        self.rooms = {}  # lowercase channel -> set of connections
        self.lock = RLock()

    def recipient_name(self, conn):
        with self.lock:
            user = self.users.get(conn)
            return user.nick if user and user.nick else '*'

    def _registered(self, conn):
        user = self.users.get(conn)
        if user is None or not user.registered:
            raise RequestError('451', 'You have not registered')
        return user

    def set_nick(self, conn, nick):
        with self.lock:
            user = self.users.setdefault(conn, User())
            if user.registered:
                raise RequestError('462', 'Nickname changes are not supported')
            if any(c != conn and u.nick.lower() == nick.lower() for c, u in self.users.items()):
                raise RequestError('433', 'Nickname is already in use', nick)
            user.nick = nick
            return user.prefix if user.registered else None

    def set_user(self, conn, username):
        with self.lock:
            user = self.users.setdefault(conn, User())
            if user.username:
                raise RequestError('462', 'Already registered USER')
            user.username = username
            return user.prefix if user.registered else None

    def join_room(self, conn, room):
        with self.lock:
            user = self._registered(conn)
            room = room.lower()
            members = self.rooms.setdefault(room, set())
            if conn in members:
                return user.prefix, room, [conn]
            members.add(conn)
            return user.prefix, room, list(members)

    def leave_room(self, conn, room):
        with self.lock:
            user = self._registered(conn)
            room = room.lower()
            members = self.rooms.get(room)
            if members is None:
                raise RequestError('403', 'No such channel', room)
            if conn not in members:
                raise RequestError('442', 'You are not on that channel', room)
            recipients = list(members)
            members.remove(conn)
            if not members:
                del self.rooms[room]
            return user.prefix, room, recipients

    def message_targets(self, conn, target):
        with self.lock:
            user = self._registered(conn)
            if target.startswith('#'):
                room = target.lower()
                members = self.rooms.get(room)
                if members is None or conn not in members:
                    raise RequestError('404', 'Cannot send to channel', room)
                return user.prefix, room, [c for c in members if c != conn]
            for c, other in self.users.items():
                if other.registered and other.nick.lower() == target.lower():
                    return user.prefix, other.nick, [c]
            raise RequestError('401', 'No such nick', target)

    def get_rooms(self, conn):
        with self.lock:
            user = self._registered(conn)
            return user.nick, [(r, len(m)) for r, m in sorted(self.rooms.items())]

    def get_room_members(self, conn, room):
        with self.lock:
            user = self._registered(conn)
            room = room.lower()
            return user.nick, room, sorted(self.users[c].nick for c in self.rooms.get(room, set()))

    def remove_user(self, conn):
        with self.lock:
            user = self.users.pop(conn, None)
            if user is None:
                return None, []
            recipients = set()
            for room in list(self.rooms):
                members = self.rooms[room]
                if conn in members:
                    members.remove(conn)
                    recipients.update(members)
                    if not members:
                        del self.rooms[room]
            return (user.prefix if user.registered else None), list(recipients)
