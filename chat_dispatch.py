"""Connect ChatManager to the team's protocol.py and transport callbacks.

on_message accepts a validated Message object from transport.py.
Each connection must provide send(line: str) and close(). send must encode
with protocol.encode_line and use its own per-connection send lock.
"""
from chat_protocol.protocol import (format_message, format_request_error,
                      encode_line, RequestError, FrameError)
from chat_manager import ChatManager

SERVER = 'chat.local'

class ChatDispatch:
    def __init__(self):
        self.manager = ChatManager()

    def _send(self, conn, line):
        try:
            conn.send(line)
        except (OSError, ConnectionError):
            conn.close()

    def _broadcast(self, targets, line):
        encode_line(line)  # validate before sending to any recipient
        for target in targets:
            self._send(target, line)

    def _reply(self, conn, code, nick, *params):
        self._send(conn, format_message(code, nick, *params, prefix=SERVER, trailing=True))

    def on_message(self, conn, request):
        m = self.manager
        try:
            cmd, p = request.command, request.params
            if cmd in ('NICK', 'USER'):
                prefix = (m.set_nick(conn, p[0]) if cmd == 'NICK'
                          else m.set_user(conn, p[0]))
                if prefix:
                    self._reply(conn, '001', m.recipient_name(conn), f'Welcome {prefix}')
            elif cmd == 'JOIN':
                prefix, room, targets = m.join_room(conn, p[0])
                self._broadcast(targets, format_message('JOIN', room, prefix=prefix))
            elif cmd == 'PART':
                prefix, room, targets = m.leave_room(conn, p[0])
                line = format_message('PART', room, *p[1:], prefix=prefix, trailing=len(p)==2)
                try:
                    encode_line(line)
                except FrameError:
                    line = format_message('PART', room, prefix=prefix)
                self._broadcast(targets, line)
            elif cmd == 'PRIVMSG':
                prefix, target, targets = m.message_targets(conn, p[0])
                self._broadcast(targets, format_message('PRIVMSG', target, p[1], prefix=prefix, trailing=True))
            elif cmd == 'LIST':
                nick, rooms = m.get_rooms(conn)
                for room, count in rooms:
                    self._reply(conn, '322', nick, room, str(count), '')
                self._reply(conn, '323', nick, 'End of LIST')
            elif cmd == 'NAMES':
                nick, room, names = m.get_room_members(conn, p[0])
                # Split NAMES replies to respect the 512-byte limit.
                batch = []
                for name in names:
                    candidate = ' '.join(batch + [name])
                    try:
                        encode_line(format_message('353', nick, '=', room, candidate, prefix=SERVER, trailing=True))
                    except FrameError:
                        self._reply(conn, '353', nick, '=', room, ' '.join(batch))
                        batch = []
                    batch.append(name)
                if batch:
                    self._reply(conn, '353', nick, '=', room, ' '.join(batch))
                self._reply(conn, '366', nick, room, 'End of NAMES list')
            elif cmd == 'QUIT':
                self.on_disconnect(conn, p[0] if p else 'bye')
                # Transport closes the connection after QUIT.
        except RequestError as exc:
            self._send(conn, format_request_error(SERVER, m.recipient_name(conn), exc))
        except FrameError:
            self._send(conn, format_message('NOTICE', m.recipient_name(conn), 'Message too long or invalid', prefix=SERVER, trailing=True))

    def on_request_error(self, conn, error):
        self._send(conn, format_request_error(SERVER, self.manager.recipient_name(conn), error))

    def on_disconnect(self, conn, reason='Connection closed'):
        prefix, targets = self.manager.remove_user(conn)
        if prefix:
            line = format_message('QUIT', reason, prefix=prefix, trailing=True)
            try:
                encode_line(line)
            except FrameError:
                line = format_message('QUIT', 'bye', prefix=prefix, trailing=True)
            self._broadcast(targets, line)
