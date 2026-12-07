"""Real TCP checks for concurrent IRC clients and framing."""

import socket
import threading
import unittest

from chat_protocol.protocol import Message
from transport import TcpChatServer


class TransportTests(unittest.TestCase):
    def test_concurrent_clients_and_fragmented_lines(self) -> None:
        received: list[str] = []
        lock = threading.Lock()
        done = threading.Event()

        def on_message(client, message: Message) -> None:
            with lock:
                received.append(message.params[0])
                if len(received) == 40:
                    done.set()
            client.send(f":chat.local NOTICE * :{message.params[0]}")

        server = TcpChatServer("127.0.0.1", 0, on_message)
        server.start()
        try:
            errors = []

            def worker(client_id: int) -> None:
                try:
                    with socket.create_connection(server.address, timeout=3) as peer:
                        peer.settimeout(3)
                        reader = peer.makefile("rb")
                        for sequence in range(10):
                            nick = f"n{client_id}x{sequence}"
                            request = f"NICK {nick}\r\n".encode()
                            peer.sendall(request[:3])
                            peer.sendall(request[3:])
                            self.assertEqual(reader.readline(),
                                             f":chat.local NOTICE * :{nick}\r\n".encode())
                except Exception as exc:
                    errors.append(exc)

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=5)
            self.assertFalse(errors, errors)
            self.assertTrue(done.wait(1), f"received {len(received)} of 40")
            self.assertEqual(len(set(received)), 40)
        finally:
            server.stop()

    def test_request_error_keeps_connection_but_bad_frame_disconnects(self) -> None:
        server = TcpChatServer("127.0.0.1", 0,
                               lambda client, message: client.send(":chat.local NOTICE * :OK"))
        server.start()
        try:
            with socket.create_connection(server.address, timeout=3) as peer:
                peer.settimeout(3)
                reader = peer.makefile("rb")
                peer.sendall(b"NOPE\r\nNICK alice\r\n")
                self.assertIn(b" 421 ", reader.readline())
                self.assertEqual(reader.readline(), b":chat.local NOTICE * :OK\r\n")
                peer.sendall(b"bad\n")
                self.assertEqual(reader.readline(), b"")
        finally:
            server.stop()


if __name__ == "__main__":
    unittest.main()
