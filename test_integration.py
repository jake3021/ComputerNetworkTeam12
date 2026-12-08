"""Team 12 loopback TCP checks. Integration: 황주하 (23013352)."""

import socket
import unittest

from chat_protocol.protocol import encode_line
from chat_protocol.smoke_chat import Peer, run_smoke
from server import build_server


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.server = build_server("127.0.0.1", 0)
        self.server.start()
        self.addCleanup(self.server.stop)

    def connect(self, nick):
        sock = socket.create_connection(self.server.address, timeout=3)
        self.addCleanup(sock.close)
        return Peer(sock, nick, timeout=3)

    def register(self, peer):
        peer.send(f"NICK {peer.nick}", f"USER {peer.nick} 0 * :{peer.nick}")
        _, reply = peer.collect("001", "registration")
        self.assertEqual(reply.params[0], peer.nick)

    def join(self, peer):
        peer.send("JOIN #study")
        peer.expect(lambda msg: msg.command == "JOIN" and msg.params == ("#study",),
                    "join #study")

    def test_three_clients_room_and_whisper_routing(self):
        run_smoke(*self.server.address, timeout=3, report=lambda _: None)

    def test_registration_and_errors_allow_retry(self):
        alice = self.connect("alice")
        bob = self.connect("bob")
        self.register(alice)
        bob.send("JOIN #study", "NICK ALICE")
        bob.expect(lambda msg: msg.command == "451", "unregistered JOIN")
        bob.expect(lambda msg: msg.command == "433", "duplicate nickname")

        self.register(bob)
        bob.send("JOIN", "JOIN #study")
        error = bob.expect(lambda msg: msg.command == "461", "malformed JOIN")
        self.assertEqual(error.params[:2], ("bob", "JOIN"))
        bob.expect(lambda msg: msg.command == "JOIN", "valid JOIN after error")

    def test_fragmented_utf8_then_combined_requests(self):
        alice = self.connect("alice")
        bob = self.connect("bob")
        for peer in (alice, bob):
            self.register(peer)
            self.join(peer)

        text = "한글 분할 수신"
        wire = encode_line(f"PRIVMSG #study :{text}")
        cut = wire.index("한".encode("utf-8")) + 1
        alice.sock.sendall(wire[:cut])
        bob.deny_chat(text)
        alice.sock.sendall(wire[cut:] + encode_line("NAMES #study"))

        result = bob.expect(
            lambda msg: msg.command == "PRIVMSG" and msg.params == ("#study", text),
            "complete UTF-8 relay",
        )
        self.assertEqual(result.prefix.split("!", 1)[0], "alice")
        replies, end = alice.collect("366", "NAMES after PRIVMSG")
        self.assertEqual(end.params[:2], ("alice", "#study"))
        self.assertTrue(any(
            msg.command == "353" and set(msg.params[-1].split()) == {"alice", "bob"}
            for msg in replies
        ), replies)


if __name__ == "__main__":
    unittest.main()
