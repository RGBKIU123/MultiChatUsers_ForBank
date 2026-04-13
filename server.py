# ============================================================
#  Chat Server — socket + threading + os
#  Run this FIRST on one machine (or localhost)
#  Then launch the Kivy client on one or two machines
# ============================================================

import socket
import threading
import os

HOST = '0.0.0.0'   # Listen on all network interfaces
PORT = 5555        # Pick any free port above 1024

# Thread-safe list of all connected client sockets
clients = []
clients_lock = threading.Lock()


def broadcast(message: bytes, sender_socket: socket.socket):
    """
    Send an encrypted message to every connected client
    except the one who sent it.

    Parameters:
        message       → raw bytes (already encrypted by the sender)
        sender_socket → excluded from the broadcast
    """
    with clients_lock:
        for client in clients[:]:          # copy so we can mutate safely
            if client is not sender_socket:
                try:
                    # Prefix every message with its 4-byte length
                    # so the receiver knows exactly how many bytes to read
                    length = len(message).to_bytes(4, 'big')
                    client.sendall(length + message)
                except OSError:
                    # Dead socket — remove it silently
                    clients.remove(client)


def handle_client(conn: socket.socket, addr):
    """
    Runs in its own daemon thread — one per connected client.
    Reads length-prefixed messages and broadcasts each one.
    """
    print(f"[+] {addr} connected   (PID {os.getpid()}, "
          f"thread {threading.current_thread().name})")

    with clients_lock:
        clients.append(conn)

    try:
        while True:
            # Step 1 — read the 4-byte length header
            raw_len = _recv_exactly(conn, 4)
            if not raw_len:
                break                          # client disconnected cleanly

            msg_len = int.from_bytes(raw_len, 'big')

            # Step 2 — read exactly that many bytes (the encrypted payload)
            data = _recv_exactly(conn, msg_len)
            if not data:
                break

            print(f"[→] {addr}  {msg_len} bytes")
            broadcast(data, sender_socket=conn)

    except (ConnectionResetError, BrokenPipeError):
        pass                                   # abrupt disconnect — move on
    finally:
        with clients_lock:
            if conn in clients:
                clients.remove(conn)
        conn.close()
        print(f"[-] {addr} disconnected")


def _recv_exactly(sock: socket.socket, n: int) -> bytes | None:
    """
    Read exactly n bytes from a socket.
    Returns None if the connection closed before n bytes arrived.
    This is necessary because TCP may deliver data in chunks.
    """
    buf = b''
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            return None
        buf += chunk
    return buf


def start_server():
    # SO_REUSEADDR lets you restart the server quickly without
    # waiting for the OS to free the port (avoids "address in use")
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((HOST, PORT))
    server.listen()

    print(f"[SERVER] Listening on {HOST}:{PORT}  "
          f"(PID {os.getpid()}, "
          f"CPU cores: {os.cpu_count()})")

    while True:
        conn, addr = server.accept()
        # Each client gets its own daemon thread so it never blocks others
        t = threading.Thread(
            target=handle_client,
            args=(conn, addr),
            daemon=True,          # thread dies when main process exits
            name=f"client-{addr}"
        )
        t.start()
        print(f"[THREADS] Active: {threading.active_count() - 1} client(s)")

if __name__ == '__main__':
    start_server()