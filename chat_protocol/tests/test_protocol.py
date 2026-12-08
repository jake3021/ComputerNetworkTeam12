import socket
import unittest

from chat_protocol.protocol import (
    FrameError,
    Message,
    RequestError,
    encode_line,
    feed_lines,
    format_message,
    format_request_error,
    parse_message,
    parse_request,
)


class FrameTests(unittest.TestCase):
    def test_split_command_then_two_complete_lines(self):
        buffer = bytearray()
        self.assertEqual(list(feed_lines(buffer, b"JOIN #stu")), [])
        self.assertEqual(buffer, b"JOIN #stu")
        self.assertEqual(
            list(feed_lines(buffer, b"dy\r\nLIST\r\n")), ["JOIN #study", "LIST"]
        )
        self.assertEqual(buffer, b"")

    def test_korean_and_delimiter_can_be_split_at_every_byte(self):
        commands = ["PRIVMSG #study :안녕하세요 여러분", "NAMES #study"]
        wire = b"".join(encode_line(line) for line in commands)
        for cut in range(len(wire) + 1):
            with self.subTest(cut=cut):
                buffer = bytearray()
                result = list(feed_lines(buffer, wire[:cut]))
                result += list(feed_lines(buffer, wire[cut:]))
                self.assertEqual(result, commands)
                self.assertEqual(buffer, b"")

    def test_connection_buffers_are_independent(self):
        alice, bob = bytearray(), bytearray()
        self.assertEqual(list(feed_lines(alice, b"NICK al")), [])
        self.assertEqual(list(feed_lines(bob, b"NICK bob\r\n")), ["NICK bob"])
        self.assertEqual(list(feed_lines(alice, b"ice\r\n")), ["NICK alice"])

    def test_ignores_empty_frames_and_keeps_incomplete_tail(self):
        buffer = bytearray()
        self.assertEqual(list(feed_lines(buffer, b"\r\nLIST\r\nJO")), ["LIST"])
        self.assertEqual(buffer, b"JO")

    def test_max_length_with_split_crlf(self):
        line = "x" * 510
        wire = encode_line(line)
        self.assertEqual(len(wire), 512)
        buffer = bytearray()
        self.assertEqual(list(feed_lines(buffer, wire[:-1])), [])
        self.assertEqual(list(feed_lines(buffer, wire[-1:])), [line])

    def test_rejects_overlong_wire_line_and_overlong_partial_line(self):
        for suffix in (b"", b"\r", b"\r\n"):
            with self.subTest(suffix=suffix), self.assertRaises(FrameError):
                list(feed_lines(bytearray(), b"x" * 511 + suffix))

    def test_rejects_bad_utf8_and_invalid_control_bytes(self):
        for wire in (b"\xff\r\n", b"LI\x00ST\r\n", b"LIST\n", b"LI\rST\r\n"):
            with self.subTest(wire=wire), self.assertRaises(FrameError):
                list(feed_lines(bytearray(), wire))

    def test_valid_line_is_yielded_before_bad_line_in_same_chunk(self):
        lines = feed_lines(bytearray(), b"LIST\r\n\xff\r\n")
        self.assertEqual(next(lines), "LIST")
        with self.assertRaises(FrameError):
            next(lines)

    def test_outbound_limit_counts_utf8_and_prefix(self):
        body = "가" * 165
        request = format_message("PRIVMSG", "#r", body, trailing=True)
        self.assertEqual(len(encode_line(request)), 509)
        delivery = format_message(
            "PRIVMSG", "#r", body, prefix="alice!alice@chat.local", trailing=True
        )
        with self.assertRaises(FrameError):
            encode_line(delivery)

    def test_encoder_blocks_embedded_line_delimiters(self):
        with self.assertRaises(FrameError):
            encode_line("LIST\r\nQUIT")


class ParserTests(unittest.TestCase):
    def test_supported_commands_and_arguments(self):
        cases = {
            "nick alice": Message("NICK", ("alice",)),
            "USER alice 0 * :Alice Example": Message(
                "USER", ("alice", "0", "*", "Alice Example")
            ),
            "JOIN #study": Message("JOIN", ("#study",)),
            "PART #study :bye all": Message("PART", ("#study", "bye all")),
            "PRIVMSG #study :안녕 여러분": Message("PRIVMSG", ("#study", "안녕 여러분")),
            "PRIVMSG bob :hi : there  ": Message("PRIVMSG", ("bob", "hi : there  ")),
            "LIST": Message("LIST"),
            "NAMES #study": Message("NAMES", ("#study",)),
            "QUIT :bye": Message("QUIT", ("bye",)),
        }
        for line, expected in cases.items():
            with self.subTest(line=line):
                self.assertEqual(parse_request(line), expected)

    def test_invalid_requests_return_distinct_error_codes(self):
        for line, code in [
            ("UNKNOWN", "421"), ("NICK", "431"), ("NICK 123", "432"),
            ("JOIN", "461"), ("JOIN study", "476"), ("JOIN #one,#two", "476"),
            ("USER alice 0 *", "461"), ("PRIVMSG", "411"), ("PRIVMSG bob :", "412"),
            ("PRIVMSG bob :  ", "412"), ("PRIVMSG @bob :hello", "401"),
            ("LIST #study", "461"), (":alice PRIVMSG bob :hi", "421"),
            ("001 alice :welcome", "421"),
        ]:
            with self.subTest(line=line), self.assertRaises(RequestError) as ctx:
                parse_request(line)
            self.assertEqual(ctx.exception.code, code)

    def test_numeric_reply_preserves_prefix(self):
        line = ":chat.local 353 alice = #study :alice bob"
        self.assertEqual(
            parse_message(line), Message("353", ("alice", "=", "#study", "alice bob"), "chat.local")
        )

    def test_format_and_parse_delivery_with_literal_colon(self):
        line = format_message(
            "PRIVMSG", "bob", ":잠깐 얘기할까요?", prefix="alice!alice@chat.local"
        )
        self.assertEqual(line, ":alice!alice@chat.local PRIVMSG bob ::잠깐 얘기할까요?")
        self.assertEqual(
            parse_message(line), Message("PRIVMSG", ("bob", ":잠깐 얘기할까요?"), "alice!alice@chat.local")
        )

    def test_error_reply_fits_even_for_long_invalid_argument(self):
        with self.assertRaises(RequestError) as ctx:
            parse_request("NICK " + "x" * 500)
        wire = encode_line(format_request_error("chat.local", "*", ctx.exception))
        line, = feed_lines(bytearray(), wire)
        self.assertEqual(parse_message(line).command, "432")


class LocalSocketTests(unittest.TestCase):
    def test_send_and_decode_over_tcp_on_loopback(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            listener.settimeout(2)
            with socket.create_connection(listener.getsockname(), timeout=2) as client:
                server, _ = listener.accept()
                with server:
                    server.settimeout(2)
                    client.sendall(
                        encode_line("JOIN #study")
                        + encode_line("PRIVMSG #study :안녕하세요")
                    )
                    client.shutdown(socket.SHUT_WR)
                    buffer = bytearray()
                    parsed = []
                    # Small reads force delimiters and UTF-8 to cross read boundaries.
                    while chunk := server.recv(1):
                        parsed.extend(parse_request(line) for line in feed_lines(buffer, chunk))
                    self.assertEqual(
                        parsed,
                        [Message("JOIN", ("#study",)), Message("PRIVMSG", ("#study", "안녕하세요"))],
                    )
                    self.assertFalse(buffer)
                    server.sendall(encode_line(":chat.local 001 alice :Welcome"))
                    server.shutdown(socket.SHUT_WR)
                    replies = []
                    while chunk := client.recv(4):
                        replies.extend(parse_message(line) for line in feed_lines(buffer, chunk))
                    self.assertEqual(replies, [Message("001", ("alice", "Welcome"), "chat.local")])


if __name__ == "__main__":
    unittest.main()
