"""TCP connection and concurrency layer for the team's IRC-style chat.

Team member: TODO (server communication and concurrent connections).
Each TCP connection has one reader thread. A lock protects each socket's writes,
so messages sent by different threads cannot be interleaved on the wire.
The application layer owns authentication, users, rooms, and message routing.
"""

from __future__ import annotations

import logging
import socket
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from chat_protocol.protocol import (
    FrameError,
    Message,
    RequestError,
    encode_line,
    feed_lines,
    format_request_error,
    parse_request,
)


_LOG = logging.getLogger(__name__)


@dataclass(eq=False)
class ClientConnection:
    """One connected TCP client; application code may keep this object."""

    socket: socket.socket
    address: tuple[str, int]
    _send_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _closed: bool = field(default=False, init=False, repr=False)

    def send(self, line: str) -> None:
        """Send one IRC line with CRLF, atomically per connection."""
        frame = encode_line(line)
        with self._send_lock:
            if self._closed:
                raise ConnectionError("client is disconnected")
            self.socket.sendall(frame)

    def close(self) -> None:
        """Disconnect, including a reader currently blocked in recv()."""
        with self._send_lock:
            if self._closed:
                return
            self._closed = True
            try:
                self.socket.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self.socket.close()


class TcpChatServer:
    """Concurrent TCP server that delivers validated IRC requests to callbacks.

    Callbacks run on the respective client's reader thread. Shared application
    state therefore needs its own lock. A callback exception disconnects only
    that client; other clients continue running.
    """

    def __init__(
        self,
        host: str,
        port: int,
        on_message: Callable[[ClientConnection, Message], None],
        on_connect: Callable[[ClientConnection], None] | None = None,
        on_disconnect: Callable[[ClientConnection], None] | None = None,
        on_request_error: Callable[[ClientConnection, RequestError], None] | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.on_message = on_message
        self.on_connect = on_connect
        self.on_disconnect = on_disconnect
        self.on_request_error = on_request_error
        self._listener: socket.socket | None = None
        self._clients: set[ClientConnection] = set()
        self._threads: set[threading.Thread] = set()
        self._lock = threading.Lock()
        self._stopping = threading.Event()
        self._accept_thread: threading.Thread | None = None

    @property
    def address(self) -> tuple[str, int]:
        if self._listener is None:
            raise RuntimeError("server has not started")
        host, port = self._listener.getsockname()[:2]
        return host, port

    def start(self) -> None:
        """Bind and start accepting clients in a background thread."""
        if self._listener is not None:
            raise RuntimeError("server already started")
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind((self.host, self.port))
            listener.listen()
            listener.settimeout(0.2)
        except BaseException:
            listener.close()
            raise
        self._listener = listener
        self._accept_thread = threading.Thread(target=self._accept_loop, name="tcp-accept", daemon=True)
        self._accept_thread.start()

    def stop(self) -> None:
        """Stop accepting, disconnect all clients, and join reader threads."""
        self._stopping.set()
        if self._listener is not None:
            self._listener.close()
        with self._lock:
            clients = tuple(self._clients)
        for client in clients:
            client.close()
        current = threading.current_thread()
        if self._accept_thread is not None and self._accept_thread is not current:
            self._accept_thread.join(timeout=2)
        with self._lock:
            threads = tuple(self._threads)
        for thread in threads:
            if thread is not current:
                thread.join(timeout=2)

    def _accept_loop(self) -> None:
        assert self._listener is not None
        while not self._stopping.is_set():
            try:
                peer_socket, address = self._listener.accept()
            except socket.timeout:
                continue
            except OSError:
                if not self._stopping.is_set():
                    _LOG.exception("accept failed")
                break
            client = ClientConnection(peer_socket, address)
            thread = threading.Thread(target=self._client_loop, args=(client,), daemon=True)
            with self._lock:
                self._clients.add(client)
                self._threads.add(thread)
            thread.start()

    def _client_loop(self, client: ClientConnection) -> None:
        try:
            if self.on_connect is not None:
                self.on_connect(client)
            pending = bytearray()
            while not self._stopping.is_set():
                chunk = client.socket.recv(4096)
                if not chunk:
                    break
                for line in feed_lines(pending, chunk):
                    try:
                        message = parse_request(line)
                    except RequestError as exc:
                        if self.on_request_error is not None:
                            self.on_request_error(client, exc)
                        else:
                            client.send(format_request_error("chat.local", "*", exc))
                        continue
                    self.on_message(client, message)
                    if message.command == "QUIT":
                        return
        except (ConnectionError, OSError, FrameError) as exc:
            _LOG.info("client %s disconnected: %s", client.address, exc)
        except Exception:
            _LOG.exception("client handler failed for %s", client.address)
        finally:
            client.close()
            with self._lock:
                self._clients.discard(client)
                self._threads.discard(threading.current_thread())
            if self.on_disconnect is not None:
                try:
                    self.on_disconnect(client)
                except Exception:
                    _LOG.exception("disconnect callback failed for %s", client.address)
