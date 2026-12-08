"""Team 12 wire format (RFC 2812 subset). Protocol: 황주하 (23013352)."""

import re
from collections.abc import Iterator
from dataclasses import dataclass

CRLF = b"\r\n"
MAX_LINE_BYTES = 512  # Includes CRLF and any server-added prefix.
_COMMAND = re.compile(r"(?:[A-Za-z]+|[0-9]{3})")
_NICK = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,8}")
_USER = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,15}")
_CHANNEL = re.compile(r"#[A-Za-z0-9][A-Za-z0-9_-]{0,48}")
_ARG_COUNTS = {
    "NICK": (1, 1), "USER": (4, 4), "JOIN": (1, 1), "PART": (1, 2),
    "PRIVMSG": (2, 2), "LIST": (0, 0), "NAMES": (1, 1), "QUIT": (0, 1),
}


class FrameError(ValueError):
    """Invalid wire framing, UTF-8, or byte length."""


class RequestError(ValueError):
    """Error in a complete request line; the connection can stay open."""

    def __init__(self, code: str, message: str, *extra: str) -> None:
        super().__init__(message)
        self.code = code
        self.extra = extra


@dataclass(frozen=True)
class Message:
    command: str
    params: tuple[str, ...] = ()
    prefix: str | None = None


def feed_lines(buffer: bytearray, chunk: bytes) -> Iterator[str]:
    """Consume the iterator before the next recv; use one buffer per peer."""
    buffer.extend(chunk)
    while True:
        end = buffer.find(CRLF)
        if end == -1:
            # A final CR may be the first half of a delimiter.
            payload = buffer[:-1] if buffer.endswith(b"\r") else buffer
            if len(payload) > MAX_LINE_BYTES - len(CRLF):
                raise FrameError("Line exceeds 512 bytes including CRLF")
            if any(c in payload for c in (b"\r", b"\n", b"\x00")):
                raise FrameError("Invalid control byte in line")
            return

        if end + len(CRLF) > MAX_LINE_BYTES:
            raise FrameError("Line exceeds 512 bytes including CRLF")
        raw = bytes(buffer[:end])
        del buffer[: end + len(CRLF)]
        if any(c in raw for c in (b"\r", b"\n", b"\x00")):
            raise FrameError("Invalid control byte in line")
        if raw:
            try:
                line = raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise FrameError("Invalid UTF-8 in line") from exc
            yield line


def _check_line(line: str) -> None:
    if any(c in line for c in "\r\n\x00"):
        raise FrameError("Pass a single line without CR, LF, or NUL")


def encode_line(line: str) -> bytes:
    """Encode one line (without a delimiter): UTF-8 followed by CRLF."""
    _check_line(line)
    try:
        data = line.encode("utf-8") + CRLF
    except UnicodeEncodeError as exc:
        raise FrameError("Invalid UTF-8 text") from exc
    if len(data) > MAX_LINE_BYTES:
        raise FrameError("Line exceeds 512 bytes including CRLF")
    return data


def _is_atom(value: str) -> bool:
    return bool(value) and not value.startswith(":") and not any(
        c.isspace() or c == "\x00" for c in value
    )


def parse_message(line: str) -> Message:
    """Parse a complete line, including numeric replies and server prefixes."""
    _check_line(line)
    prefix = None
    if line.startswith(":"):
        head, sep, line = line.partition(" ")
        prefix = head[1:]
        if not sep or not _is_atom(prefix):
            raise ValueError("Invalid message prefix")
        line = line.lstrip(" ")

    head, sep, trailing = line.partition(" :")
    words = [word for word in head.split(" ") if word]
    if not words or not _COMMAND.fullmatch(words[0]):
        raise ValueError("Invalid message command")
    if any(not _is_atom(word) for word in words[1:]):
        raise ValueError("Invalid middle parameter")
    params = words[1:]
    if sep:
        params.append(trailing)
    if len(params) > 15:
        raise ValueError("Too many parameters")
    return Message(words[0].upper(), tuple(params), prefix)


def _error_atom(value: str) -> str:
    # Keep any echoed parameter small so the error itself fits on the wire.
    return value[:32] if _is_atom(value) else "*"


def parse_request(line: str) -> Message:
    """Validate a client command without accessing nicknames or room state."""
    try:
        msg = parse_message(line)
    except FrameError:
        raise
    except ValueError as exc:
        raise RequestError("421", "Invalid command syntax", "*") from exc
    command, params = msg.command, msg.params
    if msg.prefix is not None:
        raise RequestError("421", "Client prefixes are not accepted", _error_atom(command))
    if command not in _ARG_COUNTS:
        raise RequestError("421", "Unknown command", _error_atom(command))
    if command == "NICK" and (not params or params == ("",)):
        raise RequestError("431", "No nickname given")
    if command == "PRIVMSG":
        if not params or not params[0]:
            raise RequestError("411", "No recipient given (PRIVMSG)")
        if len(params) == 1 or (len(params) == 2 and not params[1].strip()):
            raise RequestError("412", "No text to send")

    low, high = _ARG_COUNTS[command]
    if not low <= len(params) <= high:
        raise RequestError("461", "Unsupported number of parameters", command)
    if command == "NICK" and not _NICK.fullmatch(params[0]):
        raise RequestError("432", "Erroneous nickname", _error_atom(params[0]))
    if command == "USER":
        user, mode, unused, realname = params
        if not _USER.fullmatch(user) or (mode, unused) != ("0", "*") or not realname.strip():
            raise RequestError("461", "Use USER <user> 0 * :<realname>", command)
    if command in {"JOIN", "PART", "NAMES"} and not _CHANNEL.fullmatch(params[0]):
        raise RequestError("476", "Bad channel name", _error_atom(params[0]))
    if command == "PRIVMSG" and not (
        _CHANNEL.fullmatch(params[0]) or _NICK.fullmatch(params[0])
    ):
        raise RequestError("401", "Invalid nick or channel", _error_atom(params[0]))
    return msg


def format_message(
    command: str, *params: str, prefix: str | None = None, trailing: bool = False
) -> str:
    """Construct a line for encode_line; force a final colon with trailing=True."""
    if not _COMMAND.fullmatch(command):
        raise ValueError("Invalid message command")
    if len(params) > 15 or (trailing and not params):
        raise ValueError("Invalid parameter count")
    if prefix is not None and not _is_atom(prefix):
        raise ValueError("Invalid message prefix")

    words = [command.upper()]
    if prefix is not None:
        words.insert(0, ":" + prefix)
    for index, param in enumerate(params):
        _check_line(param)
        last = index == len(params) - 1
        if last and (trailing or not _is_atom(param)):
            words.append(":" + param)
        elif _is_atom(param):
            words.append(param)
        else:
            raise ValueError("Only the final parameter may contain spaces")
    return " ".join(words)


def format_request_error(server: str, recipient: str, error: RequestError) -> str:
    """Use '*' for recipient when the connection has no nickname yet."""
    return format_message(
        error.code, recipient, *error.extra, str(error), prefix=server, trailing=True
    )
