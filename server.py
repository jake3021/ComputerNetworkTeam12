"""Team 12 chat entry point. Integration: 황주하 (23013352)."""

import argparse
import logging
import threading

from chat_dispatch import ChatDispatch
from transport import TcpChatServer


def build_server(host: str, port: int) -> TcpChatServer:
    """Wire the production chat callbacks to the TCP transport."""
    chat = ChatDispatch()
    return TcpChatServer(
        host,
        port,
        on_message=chat.on_message,
        on_disconnect=chat.on_disconnect,
        on_request_error=chat.on_request_error,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Team 12 IRC-style chat server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    server = build_server(args.host, args.port)
    try:
        server.start()
    except OSError as exc:
        parser.exit(1, f"Could not start the server: {exc}\n")
    host, port = server.address
    print(f"Listening on {host}:{port} (Ctrl+C to stop)", flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()


if __name__ == "__main__":
    main()
