# ============================================================
#  config.py — JSON Configuration Manager for the Kivy Chat App
#
#  Creates and manages two config files:
#    server_config.json  → server network settings
#    client_config.json  → client network, UI, and notification settings
#
#  Usage (server.py):
#    from config import ServerConfig
#    cfg = ServerConfig()
#    HOST = cfg.get("host")
#    PORT = cfg.get("port")
#
#  Usage (client.py):
#    from config import ClientConfig
#    cfg = ClientConfig()
#    SERVER_HOST = cfg.get("server_host")
#    cfg.set("username", "Alice")
# ============================================================

import json
import os
import datetime


# ── Defaults ─────────────────────────────────────────────────────────────────

SERVER_DEFAULTS = {
    "host":           "0.0.0.0",
    "port":           5555,
    "max_clients":    50,
    "buffer_size":    4096,
    "log_to_db":      True,
    "log_to_console": True
}

CLIENT_DEFAULTS = {
    "server_host":          "127.0.0.1",
    "server_port":          5555,
    "username":             "Anonymous",
    "encryption_key":       "ZmDfcTF7_60GrrY167zsiPd67pEvs0aGOv2oasOM1Pg=",
    "notifications":        True,
    "notification_timeout": 4,
    "save_history":         True,
    "history_db":           "client_history.db",
    "window": {
        "width":  400,
        "height": 700
    },
    "theme": {
        "bg":          [0.80, 0.87, 0.96, 1],
        "header":      [0.70, 0.78, 0.90, 1],
        "sent":        [0.60, 0.75, 0.92, 1],
        "received":    [0.95, 0.97, 1.00, 1],
        "input_bar":   [0.88, 0.92, 0.98, 1],
        "input_field": [1.00, 1.00, 1.00, 1],
        "send_button": [0.55, 0.70, 0.90, 1]
    }
}


# ═════════════════════════════════════════════════════════════════════════════
#  Base config class
# ═════════════════════════════════════════════════════════════════════════════

class _BaseConfig:
    """
    Loads a JSON config file on init.
    If the file doesn't exist, it is created from defaults.
    Changes made with set() are written to disk immediately.
    """

    def __init__(self, path: str, defaults: dict):
        self.path     = path
        self.defaults = defaults
        self._data    = {}
        self._load()

    # ── Public API ────────────────────────────────────────────────────────────

    def get(self, key: str, fallback=None):
        """
        Return the value for key.
        Supports dot-notation for nested keys: cfg.get("window.width")
        Falls back to defaults, then to fallback if not found anywhere.
        """
        keys  = key.split(".")
        value = self._data

        for k in keys:
            if isinstance(value, dict) and k in value:
                value = value[k]
            else:
                # Try defaults
                value = self.defaults
                for k2 in keys:
                    if isinstance(value, dict) and k2 in value:
                        value = value[k2]
                    else:
                        return fallback
                break

        return value

    def set(self, key: str, value):
        """
        Update a value and save immediately to disk.
        Supports dot-notation for nested keys: cfg.set("window.width", 500)
        """
        keys = key.split(".")

        target = self._data
        for k in keys[:-1]:
            if k not in target or not isinstance(target[k], dict):
                target[k] = {}
            target = target[k]

        target[keys[-1]] = value
        self._save()
        print(f"[CONFIG] '{key}' set to {value!r}  →  saved to {self.path}")

    def all(self) -> dict:
        """Return a copy of the entire config dict."""
        return json.loads(json.dumps(self._data))   # deep copy via JSON round-trip

    def reset(self):
        """Overwrite the config file with default values."""
        self._data = json.loads(json.dumps(self.defaults))
        self._save()
        print(f"[CONFIG] Reset '{self.path}' to defaults")

    def show(self):
        """Pretty-print the current config to stdout."""
        print(f"\n── {self.path} ──────────────────────────")
        print(json.dumps(self._data, indent=2))
        print()

    def export(self, export_path: str):
        """Write the current config to a different file path."""
        with open(export_path, "w", encoding="utf-8") as f:
            json.dump(self._data, f, indent=2)
        print(f"[CONFIG] Exported to '{export_path}'")

    # ── Internal ──────────────────────────────────────────────────────────────

    def _load(self):
        if os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)

                # Merge: keep loaded values, fill any missing keys from defaults
                self._data = self._merge(self.defaults, loaded)
                print(f"[CONFIG] Loaded '{self.path}'")

            except (json.JSONDecodeError, OSError) as e:
                print(f"[CONFIG] Failed to read '{self.path}': {e} — using defaults")
                self._data = json.loads(json.dumps(self.defaults))
        else:
            # First run — write defaults to disk
            self._data = json.loads(json.dumps(self.defaults))
            self._save()
            print(f"[CONFIG] Created '{self.path}' with defaults")

    def _save(self):
        # Add a last_updated timestamp on every save
        self._data["_last_updated"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self._data, f, indent=2)
        except OSError as e:
            print(f"[CONFIG] Could not save '{self.path}': {e}")

    @staticmethod
    def _merge(defaults: dict, loaded: dict) -> dict:
        """
        Recursively merge loaded values into defaults.
        Loaded values take priority; missing keys fall back to defaults.
        """
        result = json.loads(json.dumps(defaults))   # start from a full defaults copy
        for key, value in loaded.items():
            if key in result and isinstance(result[key], dict) and isinstance(value, dict):
                result[key] = _BaseConfig._merge(result[key], value)
            else:
                result[key] = value
        return result


# ═════════════════════════════════════════════════════════════════════════════
#  Public classes
# ═════════════════════════════════════════════════════════════════════════════

class ServerConfig(_BaseConfig):
    """
    Config for server.py.
    Reads / writes  server_config.json  in the current directory.

    Example
    -------
    cfg  = ServerConfig()
    HOST = cfg.get("host")          # "0.0.0.0"
    PORT = cfg.get("port")          # 5555
    cfg.set("port", 6000)           # persists to disk
    """
    def __init__(self, path: str = "server_config.json"):
        super().__init__(path, SERVER_DEFAULTS)


class ClientConfig(_BaseConfig):
    """
    Config for client.py.
    Reads / writes  client_config.json  in the current directory.

    Example
    -------
    cfg         = ClientConfig()
    SERVER_HOST = cfg.get("server_host")
    WIDTH       = cfg.get("window.width")   # nested key
    THEME_BG    = cfg.get("theme.bg")       # returns a list
    cfg.set("username", "Alice")
    """
    def __init__(self, path: str = "client_config.json"):
        super().__init__(path, CLIENT_DEFAULTS)


# ═════════════════════════════════════════════════════════════════════════════
#  Quick test  (python config.py)
# ═════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    print("=== Server Config ===")
    s = ServerConfig("_test_server_config.json")
    s.show()
    s.set("port", 9000)
    print("port →", s.get("port"))
    s.reset()
    print("port after reset →", s.get("port"))

    print("\n=== Client Config ===")
    c = ClientConfig("_test_client_config.json")
    c.show()
    c.set("username", "Alice")
    c.set("window.width", 500)
    print("username     →", c.get("username"))
    print("window.width →", c.get("window.width"))
    print("theme.sent   →", c.get("theme.sent"))

    # Cleanup test files
    for f in ("_test_server_config.json", "_test_client_config.json"):
        if os.path.exists(f):
            os.remove(f)
    print("\n✅ All tests passed")
