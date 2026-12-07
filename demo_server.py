"""Small integration example for transport.py (replace with team room logic).

Team member: TODO (server communication and concurrent connections).
Other team members: add names and roles before submission.
"""

import argparse
import logging
import threading

from transport import ClientConnection, TcpChatServer


def main() -> None:
    parser = argparse.ArgumentParser(description="TCP multi-client transport demo")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    clients: set[ClientConnection] = set()
    clients_lock = threading.Lock()

    def on_connect(client: ClientConnection) -> None:
        with clients_lock:
            clients.add(client)
        client.send({"type": "welcome", "message": "Connected to the TCP demo"})

    def on_message(client: ClientConnection, message: dict) -> None:
        # Sample routing only. The team will implement room membership here.
        with clients_lock:
            recipients = tuple(clients)
        for recipient in recipients:
            try:
                recipient.send({"type": "broadcast", "from": f"{client.address[0]}:{client.address[1]}", "data": message})
            except (ConnectionError, OSError):
                recipient.close()

    def on_disconnect(client: ClientConnection) -> None:
        with clients_lock:
            clients.discard(client)

    server = TcpChatServer(args.host, args.port, on_message, on_connect, on_disconnect)
    server.start()
    print(f"Listening on {server.address[0]}:{server.address[1]} (Ctrl+C to stop)")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()


if __name__ == "__main__":
    main()
