"""Team 12 TCP smoke checks. Integration: 황주하 (23013352)."""

import argparse
from collections import deque
from contextlib import ExitStack
import secrets
import socket
import time

if __package__:
    from .protocol import encode_line, feed_lines, parse_message
else:
    from protocol import encode_line, feed_lines, parse_message


class Peer:
    def __init__(self, sock, nick, timeout):
        self.sock = sock
        self.nick = nick
        self.timeout = timeout
        self.buffer = bytearray()
        self.pending = deque()

    def send(self, *lines):
        self.sock.settimeout(self.timeout)
        self.sock.sendall(b"".join(encode_line(line) for line in lines))

    def read(self, deadline):
        while not self.pending:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            self.sock.settimeout(remaining)
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError(f"{self.nick}: server closed the connection")
            self.pending.extend(parse_message(line) for line in feed_lines(self.buffer, chunk))
        return self.pending.popleft()

    def collect(self, end_command, stage):
        deadline = time.monotonic() + self.timeout
        seen = []
        try:
            while True:
                msg = self.read(deadline)
                if msg.command == end_command:
                    return seen, msg
                seen.append(msg)
                if msg.command.isdigit() and int(msg.command) >= 400:
                    raise AssertionError(f"{self.nick}, {stage}: server replied {msg}")
        except TimeoutError as exc:
            raise AssertionError(f"{self.nick}, {stage}: timed out (received {seen!r})") from exc

    def expect(self, predicate, stage):
        deadline = time.monotonic() + self.timeout
        seen = []
        try:
            while True:
                msg = self.read(deadline)
                if predicate(msg):
                    return msg
                seen.append(msg)
        except TimeoutError as exc:
            raise AssertionError(f"{self.nick}, {stage}: timed out (received {seen!r})") from exc

    def deny_chat(self, body):
        deadline = time.monotonic() + min(0.35, self.timeout)
        try:
            while True:
                msg = self.read(deadline)
                if msg.command == "PRIVMSG" and msg.params[-1:] == (body,):
                    raise AssertionError(f"{self.nick}: received a message for someone else")
        except TimeoutError:
            pass
        finally:
            self.sock.settimeout(self.timeout)


def from_nick(msg, nick):
    return (msg.prefix or "").split("!", 1)[0].lower() == nick.lower()


def run_smoke(host, port, timeout, *, report=print):
    suffix = secrets.token_hex(3)
    study, game = f"#study_{suffix}", f"#game_{suffix}"
    with ExitStack() as stack:
        peers = []
        for label in "abc":
            nick = label + suffix
            sock = stack.enter_context(socket.create_connection((host, port), timeout=timeout))
            peer = Peer(sock, nick, timeout)
            peer.send(f"NICK {nick}", f"USER {nick} 0 * :Test user {label}")
            _, welcome = peer.collect("001", "registration")
            if welcome.params[:1] != (nick,):
                raise AssertionError(f"{nick}: invalid welcome parameters: {welcome.params!r}")
            peers.append(peer)
        a, b, c = peers
        report("PASS: three registrations")

        for peer, room in ((a, study), (b, study), (c, game)):
            peer.send(f"JOIN {room}")
            peer.expect(
                lambda m: m.command == "JOIN" and m.params[:1] == (room,) and from_nick(m, peer.nick),
                f"join {room}",
            )

        a.send("LIST")
        rooms, _ = a.collect("323", "room list")
        found = {msg.params[1]: msg.params[2] for msg in rooms if msg.command == "322" and len(msg.params) >= 3}
        if found.get(study) != "2" or found.get(game) != "1":
            raise AssertionError(f"LIST returned incorrect room counts: {found!r}")
        report("PASS: room creation, join, and LIST")

        room_text = f"같은 방 메시지 {suffix}"
        a.send(f"PRIVMSG {study} :{room_text}")
        b.expect(
            lambda m: m.command == "PRIVMSG" and m.params == (study, room_text)
            and from_nick(m, a.nick),
            "room delivery",
        )
        c.deny_chat(room_text)
        a.deny_chat(room_text)
        report("PASS: Korean room message reaches only the other members of its room")

        whisper = f"귓속말 확인 {suffix}"
        a.send(f"PRIVMSG {c.nick} :{whisper}")
        c.expect(
            lambda m: m.command == "PRIVMSG" and m.params == (c.nick, whisper)
            and from_nick(m, a.nick),
            "direct delivery",
        )
        b.deny_chat(whisper)
        report("PASS: whisper delivery across rooms")

        b.send(f"PART {study}")
        a.expect(
            lambda m: m.command == "PART" and m.params[:1] == (study,) and from_nick(m, b.nick),
            "PART notification",
        )
        c.send(f"JOIN {study}")
        a.expect(
            lambda m: m.command == "JOIN" and m.params[:1] == (study,) and from_nick(m, c.nick),
            "second room join",
        )
        c.sock.close()  # Disconnect without sending QUIT.
        a.expect(lambda m: m.command == "QUIT" and from_nick(m, c.nick), "disconnect notification")
        a.send(f"NAMES {study}")
        replies, _ = a.collect("366", "names after disconnect")
        names = {
            nick.lstrip("@+")
            for msg in replies
            if msg.command == "353" and len(msg.params) >= 4 and msg.params[2] == study
            for nick in msg.params[-1].split()
        }
        if a.nick not in names or names & {b.nick, c.nick}:
            raise AssertionError(f"Incorrect membership after PART/disconnect: {names!r}")

        b.send(f"JOIN {study}")
        b.expect(
            lambda m: m.command == "JOIN" and m.params[:1] == (study,) and from_nick(m, b.nick),
            "rejoin after disconnect",
        )
        a.send(f"PRIVMSG {study} :after-disconnect-{suffix}")
        b.expect(
            lambda m: m.command == "PRIVMSG" and m.params == (study, f"after-disconnect-{suffix}")
            and from_nick(m, a.nick),
            "chat after disconnect",
        )
        report("PASS: PART and disconnect clean up membership; remaining users can chat")

        a.send("NOPE", "LIST")
        a.expect(lambda m: m.command == "421", "unknown command error")
        a.collect("323", "response after command error")
        report("PASS: unknown command returns an error and the connection remains usable")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--host", default="127.0.0.1")
    cli.add_argument("--port", type=int, required=True)
    cli.add_argument("--timeout", type=float, default=3.0)
    args = cli.parse_args()
    if not 1 <= args.port <= 65535 or not 0 < args.timeout < float("inf"):
        cli.error("provide a valid TCP port and a positive timeout")
    try:
        run_smoke(args.host, args.port, args.timeout)
    except (AssertionError, OSError, ValueError) as exc:
        cli.exit(1, f"FAIL: {exc}\n")
