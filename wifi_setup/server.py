#!/usr/bin/env python3
"""PUUR capstone Wi-Fi provisioning page for Raspberry Pi 4 / NetworkManager.

Prototype: run with root privileges only on a WPA2-protected setup hotspot.
Does not modify the Flutter app, Firebase or main.py.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import re
import subprocess
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
WIFI_INTERFACE = os.environ.get("PUUR_WIFI_INTERFACE", "wlan0")
HOTSPOT_PROFILE = os.environ.get("PUUR_HOTSPOT_PROFILE", "Hotspot")
HOTSPOT_IP = os.environ.get("PUUR_HOTSPOT_IP", "10.42.0.1")
WEB_PORT = int(os.environ.get("PUUR_WEB_PORT", "8080"))
SETTINGS_DIR = Path("/etc/NetworkManager/system-connections")
HOTSPOT_SUBNET = ipaddress.ip_network("10.42.0.0/24")

LOGGER = logging.getLogger("puur_wifi")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

state_lock = threading.Lock()
state = {"phase": "ready", "message": "Ready to configure Wi-Fi.", "network": ""}


class NetworkError(RuntimeError):
    pass


def nm(*args: str, timeout: int = 25) -> str:
    """Run NetworkManager command without a shell; never log Wi-Fi passwords."""
    try:
        result = subprocess.run(
            ["nmcli", *args], capture_output=True, text=True,
            timeout=timeout, check=False, env={**os.environ, "LC_ALL": "C"},
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise NetworkError("NetworkManager did not respond.") from exc
    if result.returncode != 0:
        # NetworkManager messages can occasionally contain sensitive content.
        raise NetworkError("NetworkManager could not complete the connection request.")
    return result.stdout.strip()


def active_wifi_connection() -> str:
    try:
        value = nm("-g", "GENERAL.CONNECTION", "device", "show", WIFI_INTERFACE)
        return "" if value in ("--", "") else value
    except NetworkError:
        return ""


def set_state(phase: str, message: str, network: str = "") -> None:
    with state_lock:
        state.update({"phase": phase, "message": message, "network": network})
    LOGGER.info("Wi-Fi state: %s%s", phase, f" ({network})" if network else "")


def is_connecting() -> bool:
    with state_lock:
        return state["phase"] == "connecting"


def start_hotspot() -> bool:
    if active_wifi_connection() == HOTSPOT_PROFILE:
        return True
    try:
        nm("--wait", "35", "connection", "up", "id", HOTSPOT_PROFILE,
           "ifname", WIFI_INTERFACE, timeout=45)
        LOGGER.info("PUUR hotspot activated")
        return True
    except NetworkError:
        LOGGER.warning("Could not activate saved hotspot profile '%s'", HOTSPOT_PROFILE)
        return False


def bootstrap_and_watchdog() -> None:
    """Prefer a home Wi-Fi connection; fall back to the saved hotspot."""
    # Let NetworkManager try known home networks after boot first.
    time.sleep(35)
    while True:
        if not is_connecting() and not active_wifi_connection():
            start_hotspot()
        time.sleep(25)


def available_networks() -> list[str]:
    """Cached scan only: scanning is often unavailable while AP mode is active."""
    try:
        output = nm("--terse", "--escape", "no", "--get-values", "SSID",
                    "device", "wifi", "list", "ifname", WIFI_INTERFACE,
                    "--rescan", "no", timeout=15)
        return sorted({name for name in output.splitlines()
                       if name and name != "PUUR-Mat-Setup"})[:60]
    except NetworkError:
        return []


def validate_credentials(ssid: object, password: object) -> tuple[str, str]:
    if not isinstance(ssid, str) or not isinstance(password, str):
        raise ValueError("Enter a Wi-Fi name and password.")
    if not 1 <= len(ssid.encode("utf-8")) <= 32:
        raise ValueError("Wi-Fi network name must be 1–32 bytes.")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in ssid):
        raise ValueError("Wi-Fi network name contains unsupported characters.")
    # WPA2-Personal passphrases are 8–63 printable ASCII characters.
    if not 8 <= len(password) <= 63 or any(ord(ch) < 32 or ord(ch) > 126 for ch in password):
        raise ValueError("Enter a WPA/WPA2 Wi-Fi password of 8–63 printable characters.")
    return ssid, password


def keyfile_value(value: str) -> str:
    """Escape backslashes for GLib keyfile string values."""
    return value.replace("\\", "\\\\")


def write_connection_file(ssid: str, password: str) -> tuple[Path, str]:
    """Persist credentials in NetworkManager's root-only profile directory.

    No password is passed to nmcli arguments or written to project files.
    """
    conn_uuid = str(uuid.uuid4())
    name = f"PUUR-Home-{conn_uuid[:8]}"
    path = SETTINGS_DIR / f"{name}.nmconnection"
    contents = (
        "[connection]\n"
        f"id={name}\n"
        f"uuid={conn_uuid}\n"
        "type=wifi\n"
        f"interface-name={WIFI_INTERFACE}\n"
        "autoconnect=true\n"
        "autoconnect-priority=20\n\n"
        "[wifi]\n"
        "mode=infrastructure\n"
        f"ssid={keyfile_value(ssid)}\n\n"
        "[wifi-security]\n"
        "key-mgmt=wpa-psk\n"
        f"psk={keyfile_value(password)}\n\n"
        "[ipv4]\n"
        "method=auto\n\n"
        "[ipv6]\n"
        "method=auto\n"
    )
    # This directory should already exist on Raspberry Pi OS with NetworkManager.
    if not SETTINGS_DIR.is_dir():
        raise NetworkError("NetworkManager connections directory was not found.")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write(contents)
            file.flush()
            os.fsync(file.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path, conn_uuid


def connect_to_home(ssid: str, password: str) -> None:
    profile_file = None
    profile_uuid = None
    try:
        # Put credentials directly in NM's system keyfile; never in a shell command.
        profile_file, profile_uuid = write_connection_file(ssid, password)
        nm("connection", "load", str(profile_file), timeout=15)
        # Activating a client Wi-Fi profile switches wlan0 out of AP mode.
        nm("--wait", "65", "connection", "up", "uuid", profile_uuid,
           "ifname", WIFI_INTERFACE, timeout=75)
        if active_wifi_connection() != f"PUUR-Home-{profile_uuid[:8]}":
            raise NetworkError("Could not verify the new Wi-Fi connection.")
        set_state("connected", "Wi-Fi connected. You can now return to PUUR.", ssid)
    except (NetworkError, OSError) as exc:
        LOGGER.warning("Wi-Fi connection attempt failed for %r", ssid)
        if profile_uuid:
            try:
                nm("connection", "delete", "uuid", profile_uuid, timeout=20)
            except NetworkError:
                LOGGER.warning("Failed to remove unsuccessful Wi-Fi profile")
        if profile_file:
            profile_file.unlink(missing_ok=True)
        recovered = start_hotspot()
        set_state(
            "failed",
            "Could not connect. Check the network name and password, then try again."
            if recovered else "Connection failed, and hotspot recovery also failed. Check the Pi terminal.",
            ssid,
        )


class Handler(BaseHTTPRequestHandler):
    server_version = "PUURSetup/0.1"

    def log_message(self, fmt: str, *args: object) -> None:
        # Never print request bodies; only path and standard access metadata.
        LOGGER.info("HTTP %s %s", self.client_address[0], fmt % args)

    def allowed(self) -> bool:
        try:
            ip = ipaddress.ip_address(self.client_address[0])
        except ValueError:
            return False
        return (ip in HOTSPOT_SUBNET and active_wifi_connection() == HOTSPOT_PROFILE) or ip.is_loopback

    def respond(self, code: int, content: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        try:
            self.wfile.write(content)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def json_response(self, code: int, data: dict) -> None:
        self.respond(code, json.dumps(data).encode("utf-8"), "application/json; charset=utf-8")

    def check_access(self) -> bool:
        host = self.headers.get("Host", "")
        # Prevent accessing the setup endpoints via arbitrary Host names.
        if host not in {f"{HOTSPOT_IP}:{WEB_PORT}", f"localhost:{WEB_PORT}",
                        f"127.0.0.1:{WEB_PORT}"} or not self.allowed():
            self.json_response(403, {"error": "Available only on the PUUR setup hotspot."})
            return False
        return True

    def do_GET(self) -> None:
        if not self.check_access():
            return
        path = urlsplit(self.path).path
        if path == "/":
            self.respond(200, (HERE / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif path == "/api/networks":
            self.json_response(200, {"networks": available_networks(),
                                     "note": "If your network is not listed, type its name manually."})
        elif path == "/api/status":
            with state_lock:
                snapshot = dict(state)
            snapshot["hotspot_active"] = active_wifi_connection() == HOTSPOT_PROFILE
            self.json_response(200, snapshot)
        else:
            self.json_response(404, {"error": "Not found"})

    def do_POST(self) -> None:
        if not self.check_access():
            return
        if urlsplit(self.path).path != "/api/connect":
            self.json_response(404, {"error": "Not found"})
            return
        # Local pages may omit Origin; reject cross-site requests.
        origin = self.headers.get("Origin")
        if origin and origin != f"http://{HOTSPOT_IP}:{WEB_PORT}":
            self.json_response(403, {"error": "Invalid request origin"})
            return
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            self.json_response(415, {"error": "Expected JSON"})
            return
        try:
            count = int(self.headers.get("Content-Length", "0"))
            if not 1 <= count <= 1024:
                raise ValueError("Invalid request size")
            data = json.loads(self.rfile.read(count))
            ssid, password = validate_credentials(data.get("ssid"), data.get("password"))
        except (ValueError, json.JSONDecodeError, AttributeError) as exc:
            self.json_response(400, {"error": str(exc)})
            return
        with state_lock:
            if state["phase"] == "connecting":
                self.json_response(409, {"error": "Another Wi-Fi connection is already running."})
                return
            state.update({"phase": "connecting", "message": "Connecting to home Wi-Fi...", "network": ssid})
        self.json_response(202, {"message": "Connection started. This hotspot may disappear shortly."})
        threading.Thread(target=connect_to_home, args=(ssid, password), daemon=True).start()


def main() -> None:
    if os.geteuid() != 0:
        raise SystemExit("Run this local provisioning service using sudo or systemd (root).")
    if not (HERE / "index.html").exists():
        raise SystemExit("index.html must be next to server.py")
    threading.Thread(target=bootstrap_and_watchdog, daemon=True).start()
    server = ThreadingHTTPServer(("0.0.0.0", WEB_PORT), Handler)
    LOGGER.info("PUUR setup server started on port %s (hotspot address http://%s:%s)",
                WEB_PORT, HOTSPOT_IP, WEB_PORT)
    try:
        server.serve_forever(poll_interval=0.4)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
