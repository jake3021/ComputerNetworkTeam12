"""Integration checks for concurrent clients and TCP message framing."""

import json
import socket
import threading
import unittest

from transport import TcpChatServer


class TransportTests(unittest.TestCase):
    def test_concurrent_clients_and_fragmented_frames(self) -> None:
        received: list[tuple[int, int]] = []
        lock = threading.Lock()
        done = threading.Event()
        count = 40

        def on_message(client, message):
            with lock:
                received.append((message["client"], message["sequence"]))
                if len(received) == count:
                    done.set()
            client.send({"ack": message["sequence"]})

        server = TcpChatServer("127.0.0.1", 0, on_message)
        server.start()
        try:
            failures = []

            def worker(client_id):
                try:
                    with socket.create_connection(server.address, timeout=3) as peer:
                        peer.settimeout(3)
                        reader = peer.makefile("rb")
                        for sequence in range(10):
                            payload = json.dumps({"client": client_id, "sequence": sequence}).encode() + b"\n"
                            peer.sendall(payload[:3])
                            peer.sendall(payload[3:])
                            self.assertEqual(json.loads(reader.readline()), {"ack": sequence})
                except Exception as exc:
                    failures.append(exc)

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=5)
            self.assertFalse(failures, failures)
            self.assertTrue(done.wait(1), f"received {len(received)} of {count}")
            self.assertEqual(len(set(received)), count)
        finally:
            server.stop()

    def test_bad_frame_only_disconnects_its_client(self) -> None:
        server = TcpChatServer("127.0.0.1", 0, lambda client, msg: client.send(msg))
        server.start()
        try:
            with socket.create_connection(server.address, timeout=3) as bad:
                bad.settimeout(3)
                bad.sendall(b"not json\n")
                self.assertEqual(bad.recv(1), b"")
            with socket.create_connection(server.address, timeout=3) as good:
                good.settimeout(3)
                good.sendall(b'{"ok":true}\n')
                self.assertEqual(good.makefile("rb").readline(), b'{"ok":true}\n')
        finally:
            server.stop()


if __name__ == "__main__":
    unittest.main()
