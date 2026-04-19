# ============================================================
#  Chat Server — socket + threading + os
#  Run this FIRST on one machine (or localhost)
#  Then launch the Kivy client on one or two machines
# ============================================================

import socket
import threading
import os

from config import ServerConfig
from db import ChatDB

# ── Load config ────────────────────────────────────────────────
cfg = ServerConfig()

HOST        = cfg.get("host")
PORT        = cfg.get("port")
MAX_CLIENTS = cfg.get("max_clients")
BUFFER_SIZE = cfg.get("buffer_size")
LOG_TO_DB   = cfg.get("log_to_db")
LOG_CONSOLE = cfg.get("log_to_console")

# ── Database ───────────────────────────────────────────────────
db = ChatDB() if LOG_TO_DB else None

clients      = []
clients_lock = threading.Lock()


def _log(message: str, level: str = "INFO"):
    if LOG_CONSOLE:
        print(message)
    if db:
        db.log_event(level, "server", message)


def broadcast(message: bytes, sender_socket: socket.socket, sender_addr: tuple):
    recipients = 0
    with clients_lock:
        for client in clients[:]:
            if client is not sender_socket:
                try:
                    length = len(message).to_bytes(4, 'big')
                    client.sendall(length + message)
                    recipients += 1
                except OSError:
                    clients.remove(client)

    if db:
        db.log_message(sender_addr, size_bytes=len(message), recipients=recipients)


def handle_client(conn: socket.socket, addr: tuple):
    _log(f"[+] {addr} connected   (PID {os.getpid()}, "
         f"thread {threading.current_thread().name})")

    if db:
        db.log_client_connected(addr)

    with clients_lock:
        clients.append(conn)

    try:
        while True:
            raw_len = _recv_exactly(conn, 4)
            if not raw_len:
                break

            msg_len = int.from_bytes(raw_len, 'big')

            data = _recv_exactly(conn, msg_len)
            if not data:
                break

            _log(f"[→] {addr}  {msg_len} bytes")
            broadcast(data, sender_socket=conn, sender_addr=addr)

    except (ConnectionResetError, BrokenPipeError):
        pass
    finally:
        with clients_lock:
            if conn in clients:
                clients.remove(conn)
        conn.close()
        if db:
            db.log_client_disconnected(addr)
        _log(f"[-] {addr} disconnected")


def _recv_exactly(sock: socket.socket, n: int) -> bytes | None:
    buf = b''
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            return None
        buf += chunk
    return buf


def start_server():
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((HOST, PORT))
    server.listen(MAX_CLIENTS)

    _log(f"[SERVER] Listening on {HOST}:{PORT}  "
         f"(PID {os.getpid()}, "
         f"CPU cores: {os.cpu_count()}, "
         f"max_clients={MAX_CLIENTS})")

    if db:
        db.log_event("INFO", "server", f"Server started on {HOST}:{PORT}")

    try:
        while True:
            conn, addr = server.accept()
            t = threading.Thread(
                target=handle_client,
                args=(conn, addr),
                daemon=True,
                name=f"client-{addr}"
            )
            t.start()
            _log(f"[THREADS] Active: {threading.active_count() - 1} client(s)")
    except KeyboardInterrupt:
        _log("[SERVER] Shutting down...")
        if db:
            db.log_event("INFO", "server", "Server shut down gracefully")
            db.close()
        server.close()


if __name__ == '__main__':
    start_server()
