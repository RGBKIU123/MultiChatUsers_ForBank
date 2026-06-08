# MultiChatUsers_ForBank

A multi-client TCP chat server built with Python — designed for internal communication in a banking environment. Features real-time message broadcasting, thread-safe SQLite logging, Fernet encryption, and a JSON-driven configuration system.

---

## Features

- **Multi-client broadcasting** — concurrent clients communicate in real-time via a threaded TCP server
- **Length-prefixed framing** — prevents partial-message reads; each message is prefixed with a 4-byte big-endian length header
- **Thread-safe SQLite logging** — every connection, message, and server event is recorded via WAL-mode SQLite with per-thread connections
- **Fernet encryption** — messages are encrypted in transit using the `cryptography` library
- **JSON config system** — server and client settings (host, port, theme, username, etc.) are managed via auto-generated JSON files with dot-notation access and live persistence
- **Kivy GUI client** *(in development)* — cross-platform desktop client with a themed chat interface

---

## Project Structure

```
MultiChatUsers_ForBank/
├── server.py        # TCP server — accepts connections, broadcasts messages
├── client.py        # Kivy GUI client (in development)
├── db.py            # SQLite database layer (connections, messages, events)
├── config.py        # JSON config manager for server and client
├── server_config.json   # Auto-generated on first run
├── client_config.json   # Auto-generated on first run
└── chat.db          # Auto-generated SQLite database
```

---

## Requirements

- Python 3.10+
- [`cryptography`](https://pypi.org/project/cryptography/) — Fernet encryption
- [`Kivy`](https://kivy.org/) — GUI client *(server runs without it)*

Install dependencies:

```bash
pip install cryptography kivy
```

---

## Getting Started

### 1. Start the server

```bash
python server.py
```

On first run, `server_config.json` is created with defaults:

```json
{
  "host": "0.0.0.0",
  "port": 5555,
  "max_clients": 50,
  "buffer_size": 4096,
  "log_to_db": true,
  "log_to_console": true
}
```

### 2. Connect a client

```bash
python client.py
```

On first run, `client_config.json` is created. Set `server_host` to the server's IP address if running on a different machine.

To connect multiple clients, run `client.py` in separate terminals.

---



## License

MIT — see [LICENSE](LICENSE).
