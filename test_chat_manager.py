"""Independent tests of the user/channel module and its IRC callback adapter."""
import unittest
from concurrent.futures import ThreadPoolExecutor
from chat_protocol.protocol import parse_request, parse_message, encode_line, RequestError
from chat_manager import ChatManager
from chat_dispatch import ChatDispatch


class Peer:
    def __init__(self):
        self.received = []
        self.closed = False

    def send(self, line):
        encode_line(line)
        self.received.append(parse_message(line))

    def close(self):
        self.closed = True


class ChatTests(unittest.TestCase):
    def setUp(self):
        self.app = ChatDispatch()
        self.a, self.b, self.c = Peer(), Peer(), Peer()

    def request(self, peer, line):
        self.app.on_message(peer, parse_request(line))

    def login(self, peer, nick):
        self.request(peer, f'NICK {nick}')
        self.request(peer, f'USER {nick} 0 * :{nick}')
        self.assertEqual(peer.received[-1].command, '001')

    def setup_rooms(self):
        for peer, nick in zip((self.a, self.b, self.c), ('alice', 'bob', 'charlie')):
            self.login(peer, nick)
        for peer, room in ((self.a, '#study'), (self.b, '#study'), (self.c, '#game')):
            self.request(peer, f'JOIN {room}')

    def test_registration_and_duplicate(self):
        self.login(self.a, 'alice')
        self.request(self.b, 'NICK ALICE')
        self.assertEqual(self.b.received[-1].command, '433')
        self.request(self.b, 'JOIN #study')
        self.assertEqual(self.b.received[-1].command, '451')

    def test_room_routing(self):
        self.setup_rooms()
        before = [len(p.received) for p in (self.a, self.b, self.c)]
        self.request(self.a, 'PRIVMSG #STUDY :안녕하세요')
        self.assertEqual(self.b.received[-1].params, ('#study', '안녕하세요'))
        self.assertEqual([len(p.received) for p in (self.a, self.b, self.c)], [before[0], before[1]+1, before[2]])

    def test_whisper(self):
        self.setup_rooms()
        before = len(self.b.received)
        self.request(self.a, 'PRIVMSG CHARLIE :hi')
        self.assertEqual(self.c.received[-1].params, ('charlie', 'hi'))
        self.assertEqual(len(self.b.received), before)

    def test_list_and_names(self):
        self.setup_rooms()
        self.request(self.a, 'LIST')
        self.assertEqual(self.a.received[-1].command, '323')
        self.assertIn(('#study', '2'), [m.params[1:3] for m in self.a.received if m.command == '322'])
        self.request(self.a, 'NAMES #STUDY')
        self.assertEqual(self.a.received[-2].params[-1], 'alice bob')
        self.assertEqual(self.a.received[-1].command, '366')

    def test_part_quit_cleanup(self):
        self.setup_rooms()
        self.request(self.c, 'JOIN #study')
        self.request(self.b, 'PART #study :bye')
        self.assertEqual(self.b.received[-1].command, 'PART')
        self.app.on_disconnect(self.c)
        self.assertEqual(self.a.received[-1].command, 'QUIT')
        self.assertEqual(self.app.manager.get_rooms(self.a)[1], [('#study', 1)])
        before = len(self.a.received)
        self.app.on_disconnect(self.c)
        self.assertEqual(len(self.a.received), before)

    def test_nonmember_and_missing_target(self):
        self.setup_rooms()
        self.request(self.c, 'PRIVMSG #study :hi')
        self.assertEqual(self.c.received[-1].command, '404')
        self.request(self.c, 'PRIVMSG missing :hi')
        self.assertEqual(self.c.received[-1].command, '401')

    def test_concurrent_registration(self):
        manager = ChatManager()
        def reserve(peer):
            try:
                manager.set_nick(peer, 'alice')
                return True
            except RequestError:
                return False
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(reserve, [Peer() for _ in range(32)])), 1)

    def test_oversized_relay(self):
        self.setup_rooms()
        self.request(self.a, 'PRIVMSG #study :' + 'a' * 490)
        self.assertEqual(self.a.received[-1].command, 'NOTICE')


if __name__ == '__main__':
    unittest.main()
