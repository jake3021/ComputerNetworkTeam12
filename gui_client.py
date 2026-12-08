"""Team 12 desktop chat UI using the existing IRC server and protocol.

GUI contribution: TODO (fill in the member name before submission).
Networking runs in one worker thread; Tk widgets are updated only on the UI thread.
"""

from __future__ import annotations

import argparse
import queue
import re
import socket
import threading
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from chat_protocol.protocol import FrameError, encode_line, feed_lines, format_message, parse_message


ROOM_PATTERN = re.compile(r"#[A-Za-z0-9][A-Za-z0-9_-]{0,48}\Z")
NICK_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,8}\Z")
BG = "#f4f6fb"
PANEL = "#ffffff"
INK = "#19223a"
MUTED = "#68748c"
ACCENT = "#3856d8"


class IrcConnection:
    """Transfer complete IRC messages between the socket and Tk's event queue."""

    def __init__(self, host: str, port: int, nick: str, events: queue.Queue):
        self.host, self.port, self.nick = host, port, nick
        self.events = events
        self.outgoing: queue.Queue[bytes] = queue.Queue()
        self.stopping = threading.Event()
        self.sock: socket.socket | None = None
        self.thread = threading.Thread(target=self._run, name="irc-client", daemon=True)

    def start(self) -> None:
        self.thread.start()

    def send(self, line: str) -> None:
        if self.stopping.is_set():
            raise ConnectionError("서버와 연결되어 있지 않습니다.")
        self.outgoing.put(encode_line(line))

    def close(self) -> None:
        self.stopping.set()
        sock = self.sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()

    def _run(self) -> None:
        try:
            with socket.create_connection((self.host, self.port), timeout=5) as sock:
                self.sock = sock
                if self.stopping.is_set():
                    return
                sock.settimeout(0.1)
                sock.sendall(encode_line(f"NICK {self.nick}"))
                sock.sendall(encode_line(f"USER {self.nick} 0 * :{self.nick}"))
                self.events.put(("connected", None))
                buffer = bytearray()
                while not self.stopping.is_set():
                    while True:
                        try:
                            data = self.outgoing.get_nowait()
                        except queue.Empty:
                            break
                        sock.sendall(data)
                    try:
                        chunk = sock.recv(4096)
                    except socket.timeout:
                        continue
                    if not chunk:
                        break
                    for line in feed_lines(buffer, chunk):
                        self.events.put(("message", parse_message(line)))
        except (OSError, FrameError, ValueError) as exc:
            if not self.stopping.is_set():
                self.events.put(("error", str(exc)))
        finally:
            self.sock = None
            self.stopping.set()
            self.events.put(("disconnected", None))


class ChatUI:
    def __init__(self, root: tk.Tk, host: str, port: int):
        self.root = root
        self.root.title("Team 12 · 다중 채팅방")
        self.root.geometry("1060x690")
        self.root.minsize(820, 520)
        self.root.configure(bg=BG)
        self.events: queue.Queue = queue.Queue()
        self.connection: IrcConnection | None = None
        self.ready = False
        self.nick = ""
        self.joined: list[str] = []
        self.conversations: list[str] = []
        self.active: str | None = None
        self.history: dict[str, list[tuple[str, str]]] = {}
        self.members: dict[str, list[str]] = {}
        self.available_rooms: list[tuple[str, str]] = []
        self.room_dialog: tk.Toplevel | None = None
        self.room_listbox: tk.Listbox | None = None

        self.host_var = tk.StringVar(value=host)
        self.port_var = tk.StringVar(value=str(port))
        self.nick_var = tk.StringVar()
        self.status_var = tk.StringVar(value="서버 주소와 닉네임을 입력하고 연결하세요.")
        self.title_var = tk.StringVar(value="채팅방을 선택하세요")
        self._build()
        self.root.after(50, self._poll_events)
        self.root.protocol("WM_DELETE_WINDOW", self._close)

    def _build(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TFrame", background=BG)
        style.configure("Panel.TFrame", background=PANEL)
        style.configure("TLabel", background=BG, foreground=INK, font=("Segoe UI", 10))
        style.configure("Panel.TLabel", background=PANEL, foreground=INK, font=("Segoe UI", 10))
        style.configure("Title.TLabel", background=PANEL, foreground=INK, font=("Segoe UI", 15, "bold"))
        style.configure("TButton", padding=(10, 7), font=("Segoe UI", 9))
        style.configure("Accent.TButton", padding=(12, 8), background=ACCENT, foreground="white")
        style.map("Accent.TButton", background=[("active", "#2946bd"), ("disabled", "#b4bde2")])

        top = ttk.Frame(self.root, padding=(18, 14))
        top.pack(fill="x")
        ttk.Label(top, text="TEAM 12  CHAT", font=("Segoe UI", 15, "bold")).pack(side="left", padx=(0, 25))
        ttk.Label(top, text="서버").pack(side="left")
        self.host_entry = ttk.Entry(top, textvariable=self.host_var, width=17)
        self.host_entry.pack(side="left", padx=(5, 9))
        ttk.Label(top, text="포트").pack(side="left")
        self.port_entry = ttk.Entry(top, textvariable=self.port_var, width=7)
        self.port_entry.pack(side="left", padx=(5, 9))
        ttk.Label(top, text="닉네임").pack(side="left")
        self.nick_entry = ttk.Entry(top, textvariable=self.nick_var, width=14)
        self.nick_entry.pack(side="left", padx=(5, 9))
        self.connect_button = ttk.Button(top, text="연결", style="Accent.TButton", command=self._connect)
        self.connect_button.pack(side="left")

        body = ttk.Frame(self.root, padding=(18, 0, 18, 10))
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=0, minsize=190)
        body.columnconfigure(1, weight=1)
        body.columnconfigure(2, weight=0, minsize=170)
        body.rowconfigure(0, weight=1)

        left = ttk.Frame(body, style="Panel.TFrame", padding=12)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        ttk.Label(left, text="채팅방 · 귓속말", style="Title.TLabel").pack(anchor="w", pady=(2, 12))
        self.conversation_list = tk.Listbox(left, activestyle="none", bd=0, highlightthickness=0,
                                            bg=PANEL, fg=INK, selectbackground="#e2e8ff",
                                            selectforeground=INK, font=("Segoe UI", 11))
        self.conversation_list.pack(fill="both", expand=True)
        self.conversation_list.bind("<<ListboxSelect>>", self._choose_conversation)
        self.join_button = ttk.Button(left, text="+ 방 입장", command=self._join_room)
        self.join_button.pack(fill="x", pady=(10, 5))
        self.list_button = ttk.Button(left, text="전체 방 보기", command=self._open_room_list)
        self.list_button.pack(fill="x", pady=5)
        self.part_button = ttk.Button(left, text="현재 방 나가기", command=self._leave_room)
        self.part_button.pack(fill="x", pady=5)

        center = ttk.Frame(body, style="Panel.TFrame", padding=14)
        center.grid(row=0, column=1, sticky="nsew", padx=(0, 10))
        ttk.Label(center, textvariable=self.title_var, style="Title.TLabel").pack(anchor="w", pady=(0, 12))
        chat_box = ttk.Frame(center, style="Panel.TFrame")
        chat_box.pack(fill="both", expand=True)
        self.chat_text = tk.Text(chat_box, wrap="word", state="disabled", bd=0, highlightthickness=0,
                                 bg=PANEL, fg=INK, font=("Segoe UI", 10), padx=4, pady=4)
        self.chat_text.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(chat_box, command=self.chat_text.yview)
        scroll.pack(side="right", fill="y")
        self.chat_text.configure(yscrollcommand=scroll.set)
        self.chat_text.tag_configure("system", foreground=MUTED)
        self.chat_text.tag_configure("self", foreground=ACCENT)
        self.chat_text.tag_configure("peer", foreground=INK)
        compose = ttk.Frame(center, style="Panel.TFrame")
        compose.pack(fill="x", pady=(12, 0))
        self.message_entry = ttk.Entry(compose)
        self.message_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.message_entry.bind("<Return>", self._send_chat)
        self.send_button = ttk.Button(compose, text="전송", style="Accent.TButton", command=self._send_chat)
        self.send_button.pack(side="right")

        right = ttk.Frame(body, style="Panel.TFrame", padding=12)
        right.grid(row=0, column=2, sticky="nsew")
        ttk.Label(right, text="참여자", style="Title.TLabel").pack(anchor="w", pady=(2, 12))
        self.member_list = tk.Listbox(right, activestyle="none", bd=0, highlightthickness=0,
                                      bg=PANEL, fg=INK, selectbackground="#e2e8ff",
                                      selectforeground=INK, font=("Segoe UI", 10))
        self.member_list.pack(fill="both", expand=True)
        self.whisper_button = ttk.Button(right, text="귓속말 열기", command=self._open_whisper)
        self.whisper_button.pack(fill="x", pady=(10, 0))

        ttk.Label(self.root, textvariable=self.status_var, padding=(18, 2, 18, 12)).pack(fill="x")
        self.action_buttons = (self.join_button, self.list_button, self.part_button,
                               self.send_button, self.whisper_button)
        self._set_ready(False)

    def _set_ready(self, ready: bool) -> None:
        self.ready = ready
        state = "normal" if ready else "disabled"
        for button in self.action_buttons:
            button.configure(state=state)
        self.message_entry.configure(state=state)
        for entry in (self.host_entry, self.port_entry, self.nick_entry):
            entry.configure(state="disabled" if ready else "normal")
        self.connect_button.configure(state="disabled" if ready else "normal")

    def _connect(self) -> None:
        host = self.host_var.get().strip()
        nick = self.nick_var.get().strip()
        try:
            port = int(self.port_var.get())
        except ValueError:
            port = 0
        if not host or not 1 <= port <= 65535 or not NICK_PATTERN.fullmatch(nick):
            messagebox.showerror("입력 확인", "서버 주소, 1~65535 포트, 영문으로 시작하는 1~9자 닉네임을 확인하세요.")
            return
        self.nick = nick
        self.joined.clear()
        self.conversations.clear()
        self.history.clear()
        self.members.clear()
        self.active = None
        self._refresh_conversations()
        self._render_history()
        self.connection = IrcConnection(host, port, nick, self.events)
        self.connect_button.configure(state="disabled")
        self.status_var.set(f"{host}:{port}에 연결 중…")
        self.connection.start()

    def _poll_events(self) -> None:
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "connected":
                    self.status_var.set("서버에 연결됨 · 사용자 등록 중…")
                elif kind == "message":
                    self._handle_message(value)
                elif kind == "error":
                    self.status_var.set(f"연결 오류: {value}")
                elif kind == "disconnected":
                    self.connection = None
                    self._set_ready(False)
                    if not self.status_var.get().startswith("연결 오류"):
                        self.status_var.set("서버와 연결이 끊어졌습니다. 다시 연결할 수 있습니다.")
        except queue.Empty:
            pass
        self.root.after(50, self._poll_events)

    def _send_line(self, line: str) -> bool:
        try:
            if self.connection is None or not self.ready:
                raise ConnectionError("서버 등록이 완료되지 않았습니다.")
            self.connection.send(line)
            return True
        except (ConnectionError, FrameError) as exc:
            messagebox.showerror("전송 실패", str(exc))
            return False

    def _handle_message(self, message) -> None:
        command, params = message.command, message.params
        sender = (message.prefix or "").split("!", 1)[0]
        if command == "001":
            self._set_ready(True)
            self.status_var.set(f"{self.nick}님으로 접속했습니다.")
            self._send_line("LIST")
        elif command == "JOIN" and params:
            room = params[0]
            if sender.lower() == self.nick.lower():
                if room not in self.joined:
                    self.joined.append(room)
                self._add_conversation(room)
                self._select_conversation(room)
            self._append(room, "system", f"• {sender}님이 입장했습니다.")
            if self.active == room:
                self._request_names(room)
        elif command == "PART" and params:
            room = params[0]
            self._append(room, "system", f"• {sender}님이 퇴장했습니다.")
            if sender.lower() == self.nick.lower():
                if room in self.joined:
                    self.joined.remove(room)
                if room in self.conversations:
                    self.conversations.remove(room)
                self._select_conversation(self.joined[0] if self.joined else None)
            elif self.active == room:
                self._request_names(room)
            self._refresh_conversations()
        elif command == "PRIVMSG" and len(params) >= 2:
            target, body = params[0], params[-1]
            conversation = target if target.startswith("#") else f"@{sender}"
            self._add_conversation(conversation)
            self._append(conversation, "peer", f"{sender}: {body}")
            if self.active != conversation:
                self.status_var.set(f"새 메시지 · {conversation}")
        elif command == "QUIT":
            self.status_var.set(f"{sender}님이 접속을 종료했습니다.")
            if self.active and self.active.startswith("#"):
                self._request_names(self.active)
        elif command == "322" and len(params) >= 4:
            self.available_rooms.append((params[1], params[2]))
        elif command == "323":
            self._refresh_room_list()
        elif command == "353" and len(params) >= 4:
            room = params[2]
            self.members.setdefault(room, []).extend(params[-1].split())
        elif command == "366" and len(params) >= 2:
            if self.active == params[1]:
                self._refresh_members()
        elif command.isdigit() and int(command) >= 400:
            detail = params[-1] if params else "요청을 처리할 수 없습니다."
            self.status_var.set(f"오류 {command}: {detail}")
            if command in {"432", "433"} and not self.ready and self.connection:
                self.connection.close()
        elif command == "NOTICE" and params:
            self.status_var.set(params[-1])

    def _add_conversation(self, name: str) -> None:
        if name not in self.conversations:
            self.conversations.append(name)
            self._refresh_conversations()

    def _refresh_conversations(self) -> None:
        self.conversation_list.delete(0, tk.END)
        for name in self.conversations:
            self.conversation_list.insert(tk.END, name)
        if self.active in self.conversations:
            index = self.conversations.index(self.active)
            self.conversation_list.selection_set(index)
            self.conversation_list.see(index)

    def _choose_conversation(self, _event=None) -> None:
        selected = self.conversation_list.curselection()
        if selected:
            self._select_conversation(self.conversations[selected[0]])

    def _select_conversation(self, name: str | None) -> None:
        self.active = name
        self.title_var.set(name or "채팅방을 선택하세요")
        self._refresh_conversations()
        self._render_history()
        self._refresh_members()
        if name and name.startswith("#") and name in self.joined and self.ready:
            self._request_names(name)
        self.message_entry.focus_set()

    def _append(self, conversation: str, tag: str, text: str) -> None:
        items = self.history.setdefault(conversation, [])
        items.append((tag, text))
        if len(items) > 500:
            del items[: len(items) - 500]
        if self.active == conversation:
            self._render_history()

    def _render_history(self) -> None:
        self.chat_text.configure(state="normal")
        self.chat_text.delete("1.0", tk.END)
        for tag, text in self.history.get(self.active or "", []):
            self.chat_text.insert(tk.END, text + "\n", tag)
        self.chat_text.configure(state="disabled")
        self.chat_text.see(tk.END)

    def _send_chat(self, _event=None) -> None:
        text = self.message_entry.get().strip()
        if not text or not self.active:
            return
        target = self.active[1:] if self.active.startswith("@") else self.active
        line = format_message("PRIVMSG", target, text, trailing=True)
        if self._send_line(line):
            self._append(self.active, "self", f"나: {text}")
            self.message_entry.delete(0, tk.END)

    def _join_room(self, room: str | None = None) -> None:
        if room is None:
            room = simpledialog.askstring("방 입장", "방 이름을 입력하세요 (예: #study).", parent=self.root)
        if room is None:
            return
        room = room.strip()
        if not room.startswith("#"):
            room = "#" + room
        if not ROOM_PATTERN.fullmatch(room):
            messagebox.showerror("방 이름 오류", "방 이름은 # 뒤에 영문·숫자로 시작하고 영문·숫자·_·-만 사용할 수 있습니다.")
            return
        if room in self.joined:
            self._select_conversation(room)
        else:
            self._send_line(f"JOIN {room}")

    def _leave_room(self) -> None:
        if self.active and self.active in self.joined:
            self._send_line(f"PART {self.active} :bye")
        else:
            self.status_var.set("나갈 채팅방을 먼저 선택하세요.")

    def _request_names(self, room: str) -> None:
        self.members[room] = []
        self._send_line(f"NAMES {room}")

    def _refresh_members(self) -> None:
        self.member_list.delete(0, tk.END)
        if self.active and self.active.startswith("#"):
            for name in sorted(set(self.members.get(self.active, [])), key=str.casefold):
                self.member_list.insert(tk.END, name)

    def _open_whisper(self) -> None:
        selected = self.member_list.curselection()
        if selected:
            nick = self.member_list.get(selected[0])
        else:
            nick = simpledialog.askstring("귓속말", "상대방 닉네임을 입력하세요.", parent=self.root)
        if not nick:
            return
        nick = nick.strip()
        if not NICK_PATTERN.fullmatch(nick):
            messagebox.showerror("닉네임 오류", "영문으로 시작하는 1~9자 닉네임을 입력하세요.")
            return
        name = f"@{nick}"
        self._add_conversation(name)
        self._select_conversation(name)

    def _open_room_list(self) -> None:
        if self.room_dialog is not None and self.room_dialog.winfo_exists():
            self.room_dialog.lift()
            self._fetch_rooms()
            return
        dialog = tk.Toplevel(self.root)
        dialog.title("전체 채팅방")
        dialog.geometry("330x390")
        dialog.transient(self.root)
        self.room_dialog = dialog
        frame = ttk.Frame(dialog, padding=14)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="현재 채팅방", font=("Segoe UI", 13, "bold")).pack(anchor="w", pady=(0, 10))
        self.room_listbox = tk.Listbox(frame, activestyle="none", font=("Segoe UI", 10))
        self.room_listbox.pack(fill="both", expand=True)
        self.room_listbox.bind("<Double-Button-1>", lambda _: self._join_selected_room())
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(10, 0))
        ttk.Button(buttons, text="새로고침", command=self._fetch_rooms).pack(side="left")
        ttk.Button(buttons, text="선택한 방 입장", command=self._join_selected_room).pack(side="right")
        dialog.protocol("WM_DELETE_WINDOW", self._close_room_list)
        self._fetch_rooms()

    def _fetch_rooms(self) -> None:
        self.available_rooms = []
        self._send_line("LIST")

    def _refresh_room_list(self) -> None:
        if self.room_listbox is None or not self.room_listbox.winfo_exists():
            return
        self.room_listbox.delete(0, tk.END)
        for room, count in self.available_rooms:
            self.room_listbox.insert(tk.END, f"{room}  ·  {count}명")

    def _join_selected_room(self) -> None:
        if self.room_listbox is None:
            return
        selected = self.room_listbox.curselection()
        if selected:
            self._join_room(self.available_rooms[selected[0]][0])
            self._close_room_list()

    def _close_room_list(self) -> None:
        if self.room_dialog is not None:
            self.room_dialog.destroy()
        self.room_dialog = None
        self.room_listbox = None

    def _close(self) -> None:
        if self.connection is not None:
            self.connection.close()
        self.root.destroy()


def main() -> None:
    parser = argparse.ArgumentParser(description="Team 12 desktop IRC chat client")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()
    root = tk.Tk()
    ChatUI(root, args.host, args.port)
    root.mainloop()


if __name__ == "__main__":
    main()
