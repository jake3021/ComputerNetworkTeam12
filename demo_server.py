"""Small IRC transport example (replace with team room logic).

Team member: TODO (server communication and concurrent connections).
Other team members: add names and roles before submission.
"""

import argparse
import logging
import threading

from transport import ClientConnection, TcpChatServer
from chat_protocol.protocol import format_message


def main() -> None:
    parser = argparse.ArgumentParser(description="TCP multi-client transport demo")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    def on_message(client: ClientConnection, message) -> None:
        # This acknowledges framing only; the team must implement IRC command semantics.
        client.send(format_message("NOTICE", "*", f"Received {message.command}",
                                   prefix="chat.local", trailing=True))

    server = TcpChatServer(args.host, args.port, on_message)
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
