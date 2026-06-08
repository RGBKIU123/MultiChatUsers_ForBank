# ============================================================
#  WhatsApp-style Chat UI — Light Blue Theme
#  NOW WITH REAL NETWORK BACKEND
#  Python + Kivy + socket + threading + os
# ============================================================

import socket
import threading
import os

from kivy.app import App
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.scrollview import ScrollView
from kivy.uix.label import Label
from kivy.uix.anchorlayout import AnchorLayout
from kivy.uix.textinput import TextInput
from kivy.uix.button import Button
from kivy.graphics import Color, Rectangle, RoundedRectangle
from kivy.core.window import Window
from kivy.clock import Clock
import datetime

from cryptography.fernet import Fernet
from plyer import notification

from config import ClientConfig
from db import ChatDB

# ── Load config ────────────────────────────────────────────────
cfg = ClientConfig()

SERVER_HOST          = cfg.get("server_host")
SERVER_PORT          = cfg.get("server_port")
USERNAME             = cfg.get("username")
ENCRYPTION_KEY       = cfg.get("encryption_key").encode()
NOTIFICATIONS_ON     = cfg.get("notifications")
NOTIFICATION_TIMEOUT = cfg.get("notification_timeout")
SAVE_HISTORY         = cfg.get("save_history")
HISTORY_DB_PATH      = cfg.get("history_db")

# ── Window setup ──────────────────────────────────────────────
Window.size = (cfg.get("window.width"), cfg.get("window.height"))
Window.clearcolor = tuple(cfg.get("theme.bg"))

# ── Color palette (from config theme) ─────────────────────────
COLOR_BG          = tuple(cfg.get("theme.bg"))
COLOR_HEADER      = tuple(cfg.get("theme.header"))
COLOR_SENT        = tuple(cfg.get("theme.sent"))
COLOR_RECV        = tuple(cfg.get("theme.received"))
COLOR_INPUT_BAR   = tuple(cfg.get("theme.input_bar"))
COLOR_INPUT_FIELD = tuple(cfg.get("theme.input_field"))
COLOR_SEND_BTN    = tuple(cfg.get("theme.send_button"))
COLOR_TEXT_DARK   = (0.05, 0.10, 0.20, 1)
COLOR_TEXT_WHITE  = (1.00, 1.00, 1.00, 1)
COLOR_ONLINE      = (0.30, 0.70, 0.50, 1)
COLOR_HINT        = (0.50, 0.60, 0.70, 1)
COLOR_TIMESTAMP_S = (0.90, 0.95, 1.00, 1)
COLOR_TIMESTAMP_R = (0.55, 0.65, 0.75, 1)

# ── Local history database ─────────────────────────────────────
history_db = ChatDB(HISTORY_DB_PATH) if SAVE_HISTORY else None


# ═══════════════════════════════════════════════════════════════
#  🔔 NOTIFICATION HELPER
# ═══════════════════════════════════════════════════════════════
def send_notification(title, message):
    if not NOTIFICATIONS_ON:
        return
    try:
        notification.notify(
            title=title,
            message=message,
            app_name="Kivy Chat",
            timeout=NOTIFICATION_TIMEOUT,
        )
    except Exception as e:
        print(f"🔔 Notification failed: {e}")


# ═══════════════════════════════════════════════════════════════
#  🔐 ENCRYPTION
# ═══════════════════════════════════════════════════════════════
fernet = Fernet(ENCRYPTION_KEY)


def encrypt_msg(plain_text: str) -> bytes:
    return fernet.encrypt(plain_text.encode('utf-8'))


def decrypt_msg(encrypted_bytes: bytes) -> str:
    try:
        return fernet.decrypt(encrypted_bytes).decode('utf-8')
    except Exception as e:
        print(f"Decryption error: {e}")
        return "[decryption failed]"


def get_timestamp():
    now = datetime.datetime.now()
    return now.strftime("Today, %I:%M %p") \
        if now.date() == datetime.date.today() \
        else now.strftime("%b %d, %I:%M %p")


# ═══════════════════════════════════════════════════════════════
#  🌐 NETWORK LAYER
# ═══════════════════════════════════════════════════════════════
class ChatNetwork:
    def __init__(self):
        self.sock       = None
        self.connected  = False
        self.on_message = None

    def connect(self):
        try:
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.sock.connect((SERVER_HOST, SERVER_PORT))
            self.connected = True
            print(f"[NET] Connected to {SERVER_HOST}:{SERVER_PORT}  PID={os.getpid()}")

            if history_db:
                history_db.log_event(
                    "INFO", "client",
                    f"Connected to {SERVER_HOST}:{SERVER_PORT} as '{USERNAME}'"
                )

            recv_thread = threading.Thread(
                target=self._recv_loop, daemon=True, name="recv-thread"
            )
            recv_thread.start()
            print(f"[NET] Receive thread started: {recv_thread.name}")

        except (ConnectionRefusedError, OSError) as e:
            print(f"[NET] Could not connect: {e}")
            self.connected = False
            if history_db:
                history_db.log_event(
                    "ERROR", "client",
                    f"Connection failed to {SERVER_HOST}:{SERVER_PORT} — {e}"
                )

    def send(self, plain_text: str):
        if not self.connected or not self.sock:
            print("[NET] Not connected — message dropped")
            return
        try:
            encrypted = encrypt_msg(plain_text)
            length = len(encrypted).to_bytes(4, 'big')
            self.sock.sendall(length + encrypted)
            print(f"[NET] Sent {len(encrypted)} encrypted bytes")

            if history_db:
                history_db.log_sent_message(plain_text)

        except OSError as e:
            print(f"[NET] Send error: {e}")
            self.connected = False
            if history_db:
                history_db.log_event("ERROR", "client", f"Send error: {e}")

    def _recv_loop(self):
        print(f"[NET] _recv_loop running on thread '{threading.current_thread().name}'")

        while self.connected:
            try:
                raw_len = self._recv_exactly(4)
                if not raw_len:
                    break

                msg_len = int.from_bytes(raw_len, 'big')

                data = self._recv_exactly(msg_len)
                if not data:
                    break

                plain_text = decrypt_msg(data)
                timestamp  = get_timestamp()

                if history_db:
                    history_db.log_received_message(plain_text)

                if self.on_message:
                    Clock.schedule_once(
                        lambda dt, t=plain_text, ts=timestamp: self.on_message(t, ts), 0
                    )

            except (OSError, ConnectionResetError):
                break

        self.connected = False
        print("[NET] Connection closed — recv loop exited")
        if history_db:
            history_db.log_event("INFO", "client", "Disconnected from server")

    def _recv_exactly(self, n: int) -> bytes | None:
        buf = b''
        while len(buf) < n:
            try:
                chunk = self.sock.recv(n - len(buf))
            except OSError:
                return None
            if not chunk:
                return None
            buf += chunk
        return buf


# ═══════════════════════════════════════════════════════════════
#  HELPER: ColorBox
# ═══════════════════════════════════════════════════════════════
class ColorBox(BoxLayout):
    def __init__(self, bg_color, **kwargs):
        super().__init__(**kwargs)
        with self.canvas.before:
            Color(*bg_color)
            self.rect = Rectangle(size=self.size, pos=self.pos)
        self.bind(size=self._update_rect, pos=self._update_rect)

    def _update_rect(self, *args):
        self.rect.size = self.size
        self.rect.pos  = self.pos


# ═══════════════════════════════════════════════════════════════
#  WIDGET: ChatBubble
# ═══════════════════════════════════════════════════════════════
class ChatBubble(AnchorLayout):
    def __init__(self, text, kind="sent", time="", **kwargs):
        super().__init__(**kwargs)

        if kind == "sent":
            self.anchor_x = "right"
            bubble_color  = COLOR_SENT
            text_color    = COLOR_TEXT_WHITE
            time_color    = COLOR_TIMESTAMP_S
        else:
            self.anchor_x = "left"
            bubble_color  = COLOR_RECV
            text_color    = COLOR_TEXT_DARK
            time_color    = COLOR_TIMESTAMP_R

        self.size_hint_y = None
        self.height      = 48

        inner = BoxLayout(
            orientation='vertical',
            size_hint=(None, None),
            spacing=2,
            padding=(14, 8, 14, 6),
        )

        max_width = Window.width * 0.65

        msg_label = Label(
            text=text, font_size=15, color=text_color,
            size_hint=(None, None), halign="left", valign="middle",
        )
        msg_label.text_size = (max_width, None)
        msg_label.texture_update()
        msg_label.width  = msg_label.texture_size[0]
        msg_label.height = msg_label.texture_size[1]

        time_label = Label(
            text=time, font_size=11, color=time_color,
            size_hint=(None, None), halign="right", valign="middle",
        )
        time_label.text_size = (max_width, None)
        time_label.texture_update()
        time_label.width  = max_width
        time_label.height = time_label.texture_size[1] + 4

        inner.width  = max(msg_label.texture_size[0],
                           time_label.texture_size[0]) + 28
        inner.height = (msg_label.texture_size[1] +
                        time_label.texture_size[1] + 24)
        self.height  = inner.height + 8

        with inner.canvas.before:
            Color(*bubble_color)
            inner.bg_rect = RoundedRectangle(
                size=inner.size, pos=inner.pos, radius=[14])
        inner.bind(
            size=lambda w, v: setattr(w.bg_rect, 'size', v),
            pos =lambda w, v: setattr(w.bg_rect, 'pos',  v)
        )

        inner.add_widget(msg_label)
        inner.add_widget(time_label)
        self.add_widget(inner)


# ═══════════════════════════════════════════════════════════════
#  WIDGET: ChatArea
# ═══════════════════════════════════════════════════════════════
class ChatArea(ScrollView):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.scroll_y = 0

        self.messages_box = BoxLayout(
            orientation='vertical',
            size_hint_y=None,
            spacing=6,
            padding=[10, 10, 10, 10],
        )
        self.messages_box.bind(minimum_height=self.messages_box.setter('height'))
        self.add_widget(self.messages_box)

    def add_message(self, text, kind="sent", time=""):
        self.messages_box.add_widget(ChatBubble(text=text, kind=kind, time=time))
        if kind == "recv":
            send_notification(title="📩 New message", message=text)
        Clock.schedule_once(lambda dt: setattr(self, 'scroll_y', 0), 0.05)


# ═══════════════════════════════════════════════════════════════
#  WIDGET: InputBar
# ═══════════════════════════════════════════════════════════════
class InputBar(ColorBox):
    def __init__(self, chat_area, network: ChatNetwork, **kwargs):
        super().__init__(
            bg_color=COLOR_INPUT_BAR,
            orientation='horizontal',
            size_hint_y=None,
            height=64,
            padding=[10, 10, 10, 10],
            spacing=8,
            **kwargs
        )
        self.chat_area = chat_area
        self.network   = network

        self.text_input = TextInput(
            hint_text="Type a message...",
            multiline=False,
            font_size=15,
            foreground_color=COLOR_TEXT_DARK,
            hint_text_color=COLOR_HINT,
            background_color=COLOR_INPUT_FIELD,
            cursor_color=COLOR_ONLINE,
            padding=[12, 10, 12, 10],
        )
        self.text_input.bind(on_text_validate=self.send_message)

        send_btn = Button(
            text="Send", font_size=15, bold=True,
            size_hint_x=None, width=80,
            background_color=COLOR_SEND_BTN,
            color=(1, 1, 1, 1),
        )
        send_btn.bind(on_press=self.send_message)

        self.add_widget(self.text_input)
        self.add_widget(send_btn)

    def send_message(self, *args):
        plain_text = self.text_input.text.strip()
        if not plain_text:
            return

        time = get_timestamp()
        self.chat_area.add_message(text=plain_text, kind="sent", time=time)
        self.network.send(plain_text)
        send_notification(title="✅ Message Sent", message=f"{USERNAME}: {plain_text}")
        self.text_input.text = ""


# ═══════════════════════════════════════════════════════════════
#  WIDGET: ChatLayout
# ═══════════════════════════════════════════════════════════════
class ChatLayout(ColorBox):
    def __init__(self, network: ChatNetwork, **kwargs):
        super().__init__(bg_color=COLOR_BG, orientation='vertical', **kwargs)

        header = ColorBox(
            bg_color=COLOR_HEADER,
            orientation='horizontal',
            size_hint_y=None, height=60,
            padding=[16, 0, 16, 0],
        )
        avatar = Label(text="🧑", font_size=26, size_hint_x=None, width=44)

        name_stack = BoxLayout(orientation='vertical')
        name_label = Label(
            text=f"{USERNAME} 🔐🔔",
            font_size=16, bold=True,
            color=COLOR_TEXT_DARK,
            halign='left', valign='bottom',
        )
        name_label.bind(size=name_label.setter('text_size'))

        notif_status = "on" if NOTIFICATIONS_ON else "off"
        status_label = Label(
            text=f"● live · encrypted · notifications {notif_status}",
            font_size=12, color=COLOR_ONLINE,
            halign='left', valign='top',
        )
        status_label.bind(size=status_label.setter('text_size'))

        name_stack.add_widget(name_label)
        name_stack.add_widget(status_label)
        header.add_widget(avatar)
        header.add_widget(name_stack)

        chat_area = ChatArea()
        input_bar = InputBar(chat_area=chat_area, network=network)

        network.on_message = lambda text, ts: \
            chat_area.add_message(text=text, kind="recv", time=ts)

        self.add_widget(header)
        self.add_widget(chat_area)
        self.add_widget(input_bar)


# ═══════════════════════════════════════════════════════════════
#  APP
# ═══════════════════════════════════════════════════════════════
class ChatApp(App):
    def build(self):
        self.title = f"Kivy Chat 🔐🔔 — {USERNAME}"
        self.network = ChatNetwork()
        self.network.connect()
        return ChatLayout(network=self.network)

    def on_stop(self):
        if self.network.sock:
            self.network.sock.close()
            print("[APP] Socket closed on exit")
        if history_db:
            history_db.close()
            print("[APP] History DB closed on exit")


ChatApp().run()
