"""OBS Studio automation helpers (pure Python 3 stdlib).

Includes:
- RFC 6455 WebSocket + obs-websocket v5 client with SHA-256 authentication.
- Exact OBS macOS CoreAudio multi-channel name sanitizer & key mapper.
- Vertical 9:16 (1080x1920 @ 30fps) profile (basic.ini) & multi-scene JSON generators
  with `.pre-agent.bak` backup preservation.
- `scrcpy` Android USB vertical camera command builder.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import struct
from typing import Any, Mapping, Sequence
from urllib.parse import urlparse

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

# obs-websocket v5 opcodes
OP_HELLO = 0
OP_IDENTIFY = 1
OP_IDENTIFIED = 2
OP_EVENT = 5
OP_REQUEST = 6
OP_REQUEST_RESPONSE = 7

OBS_RPC_VERSION = 1


class OBSWebSocketError(RuntimeError):
    """Raised on WebSocket handshake, framing, auth, or obs-websocket RPC failure."""

    def __init__(self, message: str, *, code: int | None = None, comment: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.comment = comment


# ---------------------------------------------------------------------------
# CoreAudio multi-channel mapping
# ---------------------------------------------------------------------------


def sanitize_device_name(name: str) -> str:
    """Apply OBS macOS CoreAudio device-name sanitization.

    Rule:
    - Take the last 64 characters of ``name``.
    - Keep alphanumeric characters (`str.isalnum`).
    - Replace ``-``, ``_``, ``:``, and `` `` (space) with ``_``.
    - Drop all other characters (punctuation such as commas/parens, etc.).
    """
    tail = name[-64:]
    out: list[str] = []
    for ch in tail:
        if ch.isalnum():
            out.append(ch)
        elif ch in ("-", "_", ":", " "):
            out.append("_")
    return "".join(out)


def coreaudio_channel_key(device_name: str, channel: int) -> str:
    """Return OBS CoreAudio key ``output-<sanitized>-<1-based-ch>``."""
    if isinstance(channel, bool) or not isinstance(channel, int) or channel < 1:
        raise ValueError(f"Channel must be a 1-based positive integer, got {channel!r}")
    sanitized = sanitize_device_name(device_name)
    if not sanitized:
        raise ValueError(f"Device name {device_name!r} sanitizes to an empty string")
    return f"output-{sanitized}-{channel}"


def build_coreaudio_input_settings(
    device_name: str,
    channel_map: Sequence[int] | Mapping[int, Any] | None = None,
    *,
    device_id: str | None = None,
    enable_downmix: bool = False,
) -> dict[str, Any]:
    """Build OBS ``coreaudio_input_capture`` settings with exact channel keys.

    When ``channel_map`` is a sequence of 1-based hardware channels (e.g. ``[1, 2]``),
    maps them in order to 0-based output indices. When it is a mapping ``{ch: val}``,
    emits ``output-<sanitized>-<ch>: val`` verbatim.
    """
    settings: dict[str, Any] = {
        "device_id": device_id if device_id is not None else device_name,
        "enable_downmix": bool(enable_downmix),
    }
    if channel_map is not None:
        if isinstance(channel_map, Mapping):
            for ch, val in channel_map.items():
                settings[coreaudio_channel_key(device_name, int(ch))] = val
        else:
            for out_idx, ch in enumerate(channel_map):
                settings[coreaudio_channel_key(device_name, ch)] = out_idx
    return settings


# ---------------------------------------------------------------------------
# Vertical 9:16 profile & multi-scene generators with backup
# ---------------------------------------------------------------------------


def generate_vertical_basic_ini(
    *,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
    sample_rate: int = 48000,
    channel_setup: str = "Stereo",
    encoder: str = "vt_h264_hw",
    rec_format: str = "hybrid_mov",
    video_bitrate_kbps: int = 8000,
    audio_bitrate_kbps: int = 192,
    rec_path: str | None = None,
) -> str:
    """Generate an OBS ``basic.ini`` configured for vertical 9:16 recording."""
    if width <= 0 or height <= 0:
        raise ValueError(f"Invalid canvas size: {width}x{height}")
    if fps <= 0:
        raise ValueError(f"FPS must be positive, got {fps}")
    if sample_rate <= 0:
        raise ValueError(f"Sample rate must be positive, got {sample_rate}")

    lines = [
        "[Video]",
        f"BaseCX={width}",
        f"BaseCY={height}",
        f"OutputCX={width}",
        f"OutputCY={height}",
        "FPSType=0",
        f"FPSCommon={fps}",
        "",
        "[Audio]",
        f"SampleRate={sample_rate}",
        f"ChannelSetup={channel_setup}",
        "",
        "[Output]",
        "Mode=Simple",
        "",
        "[SimpleOutput]",
        f"RecFormat2={rec_format}",
        f"RecEncoder={encoder}",
        f"VBitrate={video_bitrate_kbps}",
        f"ABitrate={audio_bitrate_kbps}",
        "RecQuality=Stream",
    ]
    if rec_path:
        lines.append(f"FilePath={rec_path}")
    lines.append("")
    return "\n".join(lines)


def _scene_item(
    name: str,
    *,
    item_id: int,
    pos_x: float = 0.0,
    pos_y: float = 0.0,
    scale_x: float = 1.0,
    scale_y: float = 1.0,
    visible: bool = True,
) -> dict[str, Any]:
    return {
        "name": name,
        "id": item_id,
        "visible": visible,
        "locked": False,
        "pos": {"x": float(pos_x), "y": float(pos_y)},
        "scale": {"x": float(scale_x), "y": float(scale_y)},
        "rot": 0.0,
        "align": 5,
        "bounds_type": 0,
    }


def generate_scene_collection(
    name: str,
    *,
    scenes: Sequence[dict[str, Any]] | None = None,
    inputs: Sequence[dict[str, Any]] | None = None,
    width: int = 1080,
    height: int = 1920,
    camera_source: str = "Camera",
    audio_source: str = "Audio Interface",
    audio_device_id: str | None = None,
    audio_channels: Sequence[int] | None = (1, 2),
) -> dict[str, Any]:
    """Generate a parameterized OBS multi-scene collection JSON dict for vertical 9:16."""
    if not name or not name.strip():
        raise ValueError("Scene collection name must be non-empty")

    if inputs is None:
        audio_settings = build_coreaudio_input_settings(
            audio_source,
            audio_channels,
            device_id=audio_device_id,
            enable_downmix=False,
        )
        sources_list: list[dict[str, Any]] = [
            {
                "name": camera_source,
                "id": "av_capture_input_v2",
                "settings": {"buffering": False},
                "muted": False,
            },
            {
                "name": audio_source,
                "id": "coreaudio_input_capture",
                "settings": audio_settings,
                "muted": False,
            },
        ]
    else:
        sources_list = list(inputs)

    if scenes is None:
        scene_defs = [
            {
                "name": "Full Camera",
                "id": "scene",
                "settings": {
                    "items": [
                        _scene_item(camera_source, item_id=1),
                        _scene_item(audio_source, item_id=2),
                    ]
                },
            },
            {
                "name": "Cropped Detail",
                "id": "scene",
                "settings": {
                    "items": [
                        _scene_item(
                            camera_source,
                            item_id=1,
                            pos_x=round(-width * 0.15, 2),
                            pos_y=round(-height * 0.10, 2),
                            scale_x=1.3,
                            scale_y=1.3,
                        ),
                        _scene_item(audio_source, item_id=2),
                    ]
                },
            },
            {
                "name": "Audio Only Card",
                "id": "scene",
                "settings": {
                    "items": [
                        _scene_item(camera_source, item_id=1, visible=False),
                        _scene_item(audio_source, item_id=2),
                    ]
                },
            },
        ]
    else:
        scene_defs = list(scenes)

    scene_order = [{"name": s["name"]} for s in scene_defs]
    current_scene = scene_order[0]["name"] if scene_order else ""

    return {
        "name": name,
        "current_scene": current_scene,
        "current_program_scene": current_scene,
        "scene_order": scene_order,
        "canvas_width": width,
        "canvas_height": height,
        "sources": [*sources_list, *scene_defs],
    }


def write_with_backup(
    path: str | Path,
    content: str,
    *,
    backup_suffix: str = ".pre-agent.bak",
) -> dict[str, Any]:
    """Write ``content`` to ``path``, preserving an existing file as ``<name><backup_suffix>``."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    backup_path: Path | None = None
    backup_created = False

    if target.exists():
        candidate = target.with_name(target.name + backup_suffix)
        backup_path = candidate
        if not candidate.exists():
            shutil.copy2(target, candidate)
            backup_created = True

    tmp_path = target.with_name(f".{target.name}.tmp")
    tmp_path.write_text(content, encoding="utf-8")
    os.replace(tmp_path, target)

    return {
        "ok": True,
        "path": str(target),
        "bytes": len(content.encode("utf-8")),
        "backup_path": str(backup_path) if backup_path else None,
        "backup_created": backup_created,
    }


# ---------------------------------------------------------------------------
# scrcpy Android USB vertical camera builder
# ---------------------------------------------------------------------------


def check_scrcpy_available(binary: str | None = None) -> str | None:
    """Return resolved path to ``scrcpy`` binary, or ``None`` if absent."""
    return shutil.which(binary or "scrcpy")


def build_scrcpy_camera_cmd(
    *,
    serial: str | None = None,
    camera_facing: str | None = "back",
    camera_size: str | None = "1920x1080",
    camera_fps: int | None = 30,
    capture_orientation: int = 90,
    no_audio: bool = True,
    window_title: str = "Android Camera",
    binary: str = "scrcpy",
    extra_args: Sequence[str] = (),
) -> list[str]:
    """Build a parameterized ``scrcpy`` command for vertical Android USB camera capture."""
    cmd: list[str] = [binary]
    if serial:
        cmd += ["-s", serial]
    cmd.append("--video-source=camera")
    if camera_facing:
        if camera_facing not in ("back", "front", "external"):
            raise ValueError(f"Unsupported camera_facing: {camera_facing!r}")
        cmd.append(f"--camera-facing={camera_facing}")
    if camera_size:
        cmd.append(f"--camera-size={camera_size}")
    if camera_fps is not None:
        if camera_fps <= 0:
            raise ValueError(f"camera_fps must be positive, got {camera_fps}")
        cmd.append(f"--camera-fps={camera_fps}")
    if capture_orientation not in (0, 90, 180, 270):
        raise ValueError(f"capture_orientation must be 0/90/180/270, got {capture_orientation}")
    cmd.append(f"--capture-orientation={capture_orientation}")
    if no_audio:
        cmd.append("--no-audio")
    if window_title:
        cmd.append(f"--window-title={window_title}")
    cmd.extend(extra_args)
    return cmd


# ---------------------------------------------------------------------------
# Pure-stdlib RFC 6455 + obs-websocket v5 client
# ---------------------------------------------------------------------------


def compute_obs_auth_secret(password: str, salt: str, challenge: str) -> str:
    """Compute obs-websocket v5 SHA-256 challenge-response auth string."""
    secret_raw = hashlib.sha256((password + salt).encode("utf-8")).digest()
    secret_b64 = base64.b64encode(secret_raw).decode("ascii")
    auth_raw = hashlib.sha256((secret_b64 + challenge).encode("utf-8")).digest()
    return base64.b64encode(auth_raw).decode("ascii")


class OBSWebSocketClient:
    """Minimal pure-stdlib RFC 6455 client speaking ``obs-websocket`` v5."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 4455,
        password: str | None = None,
        *,
        path: str = "/",
        timeout: float = 5.0,
        event_subscriptions: int = 0,
    ) -> None:
        self.host = host
        self.port = int(port)
        self.password = password if password is not None else os.environ.get("OBS_WEBSOCKET_PASSWORD")
        self.path = path if path.startswith("/") else f"/{path}"
        self.timeout = float(timeout)
        self.event_subscriptions = int(event_subscriptions)
        self._sock: socket.socket | None = None
        self._buf = bytearray()
        self._req_counter = 0

    @classmethod
    def from_url(
        cls,
        url: str,
        password: str | None = None,
        *,
        timeout: float = 5.0,
        event_subscriptions: int = 0,
    ) -> "OBSWebSocketClient":
        parsed = urlparse(url)
        if parsed.scheme != "ws":
            raise OBSWebSocketError(f"Only ws:// URLs are supported, got {parsed.scheme!r}")
        if not parsed.hostname:
            raise OBSWebSocketError(f"Invalid WebSocket URL: {url!r}")
        port = parsed.port or 4455
        path = parsed.path or "/"
        return cls(
            host=parsed.hostname,
            port=port,
            password=password,
            path=path,
            timeout=timeout,
            event_subscriptions=event_subscriptions,
        )

    def __enter__(self) -> "OBSWebSocketClient":
        self.connect()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    # --- Low-level RFC 6455 helpers ---

    def _recv_exact(self, n: int) -> bytes:
        assert self._sock is not None
        while len(self._buf) < n:
            chunk = self._sock.recv(max(4096, n - len(self._buf)))
            if not chunk:
                raise OBSWebSocketError("WebSocket connection closed unexpectedly")
            self._buf.extend(chunk)
        data = bytes(self._buf[:n])
        del self._buf[:n]
        return data

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        if self._sock is None:
            raise OBSWebSocketError("Not connected")
        mask_key = os.urandom(4)
        length = len(payload)
        header = bytearray([0x80 | (opcode & 0x0F)])
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        header.extend(mask_key)
        masked = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))
        self._sock.sendall(bytes(header) + masked)

    def _recv_frame(self) -> tuple[int, bytes]:
        msg_opcode: int | None = None
        parts: list[bytes] = []
        while True:
            b1, b2 = self._recv_exact(2)
            fin = bool(b1 & 0x80)
            opcode = b1 & 0x0F
            masked = bool(b2 & 0x80)
            length = b2 & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._recv_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._recv_exact(8))[0]
            mask_key = self._recv_exact(4) if masked else b""
            payload = self._recv_exact(length)
            if masked:
                payload = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))

            # Control frames may appear between fragmented data frames.
            if opcode == 0x9:  # Ping -> Pong
                self._send_frame(0xA, payload)
                continue
            if opcode == 0xA:  # Pong
                continue
            if opcode == 0x8:  # Close
                code = struct.unpack("!H", payload[:2])[0] if len(payload) >= 2 else None
                reason = payload[2:].decode("utf-8", errors="replace") if len(payload) > 2 else ""
                raise OBSWebSocketError(f"Server closed WebSocket (code={code}): {reason}", code=code, comment=reason)

            if opcode == 0x0:
                if msg_opcode is None:
                    raise OBSWebSocketError("Unexpected continuation frame")
                parts.append(payload)
            else:
                msg_opcode = opcode
                parts = [payload]

            if fin:
                return msg_opcode, b"".join(parts)

    def _send_json(self, obj: dict[str, Any]) -> None:
        self._send_frame(0x1, json.dumps(obj).encode("utf-8"))

    def _recv_json(self) -> dict[str, Any]:
        while True:
            opcode, data = self._recv_frame()
            if opcode != 0x1:
                continue
            parsed = json.loads(data.decode("utf-8"))
            if not isinstance(parsed, dict):
                raise OBSWebSocketError(f"Expected JSON object message, got {type(parsed).__name__}")
            return parsed

    # --- Handshake & obs-websocket v5 session ---

    def connect(self) -> dict[str, Any]:
        """Open TCP socket, complete RFC 6455 upgrade, and authenticate via v5 Hello/Identify."""
        if self._sock is not None:
            self.close()
        sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        sock.settimeout(self.timeout)
        self._sock = sock
        self._buf.clear()

        ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
        expected_accept = base64.b64encode(
            hashlib.sha1((ws_key + _WS_GUID).encode("ascii")).digest()
        ).decode("ascii")

        host_hdr = f"[{self.host}]:{self.port}" if ":" in self.host else f"{self.host}:{self.port}"
        req = (
            f"GET {self.path} HTTP/1.1\r\n"
            f"Host: {host_hdr}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {ws_key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n"
            f"\r\n"
        )
        sock.sendall(req.encode("ascii"))

        while b"\r\n\r\n" not in self._buf:
            chunk = sock.recv(4096)
            if not chunk:
                self.close()
                raise OBSWebSocketError("Connection closed during WebSocket HTTP upgrade")
            self._buf.extend(chunk)

        sep = self._buf.index(b"\r\n\r\n")
        header_bytes = bytes(self._buf[:sep])
        del self._buf[: sep + 4]

        header_lines = header_bytes.decode("iso-8859-1").split("\r\n")
        if not header_lines or " 101 " not in header_lines[0]:
            self.close()
            raise OBSWebSocketError(f"WebSocket upgrade rejected: {header_lines[0] if header_lines else '<empty>'}")
        headers: dict[str, str] = {}
        for line in header_lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()
        if headers.get("sec-websocket-accept") != expected_accept:
            self.close()
            raise OBSWebSocketError("Invalid Sec-WebSocket-Accept header in upgrade response")

        try:
            hello = self._recv_json()
            if hello.get("op") != OP_HELLO:
                raise OBSWebSocketError(f"Expected obs-websocket Hello (op=0), got {hello!r}")
            hello_data = hello.get("d") or {}
            rpc_version = int(hello_data.get("rpcVersion", OBS_RPC_VERSION))

            identify_data: dict[str, Any] = {
                "rpcVersion": rpc_version,
                "eventSubscriptions": self.event_subscriptions,
            }
            auth_info = hello_data.get("authentication")
            if isinstance(auth_info, dict):
                if not self.password:
                    raise OBSWebSocketError(
                        "OBS WebSocket requires authentication; pass --password or set OBS_WEBSOCKET_PASSWORD"
                    )
                identify_data["authentication"] = compute_obs_auth_secret(
                    self.password,
                    str(auth_info["salt"]),
                    str(auth_info["challenge"]),
                )

            self._send_json({"op": OP_IDENTIFY, "d": identify_data})
            identified = self._recv_json()
            if identified.get("op") != OP_IDENTIFIED:
                raise OBSWebSocketError(f"Expected obs-websocket Identified (op=2), got {identified!r}")
            return identified.get("d") or {}
        except Exception:
            self.close()
            raise

    def close(self) -> None:
        """Send close frame (best effort) and close underlying socket."""
        sock = self._sock
        self._sock = None
        if sock is not None:
            try:
                mask = os.urandom(4)
                sock.sendall(bytes([0x88, 0x80]) + mask)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
        self._buf.clear()

    def request(
        self,
        request_type: str,
        request_data: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        """Send an obs-websocket v5 Request and return ``responseData``."""
        if self._sock is None:
            raise OBSWebSocketError("Not connected")
        if timeout is not None:
            self._sock.settimeout(timeout)
        self._req_counter += 1
        req_id = f"mpa-{self._req_counter}"
        payload: dict[str, Any] = {
            "requestType": request_type,
            "requestId": req_id,
        }
        if request_data is not None:
            payload["requestData"] = request_data
        self._send_json({"op": OP_REQUEST, "d": payload})

        while True:
            msg = self._recv_json()
            if msg.get("op") == OP_EVENT:
                continue
            if msg.get("op") != OP_REQUEST_RESPONSE:
                continue
            d = msg.get("d") or {}
            if d.get("requestId") != req_id:
                continue
            status = d.get("requestStatus") or {}
            if not status.get("result"):
                code = status.get("code")
                comment = status.get("comment") or ""
                raise OBSWebSocketError(
                    f"OBS request {request_type} failed (code={code}): {comment}",
                    code=code,
                    comment=comment,
                )
            return dict(d.get("responseData") or {})

    # --- High-level v5 RPC helpers ---

    def get_scene_list(self) -> dict[str, Any]:
        return self.request("GetSceneList")

    def set_current_program_scene(self, scene_name: str) -> dict[str, Any]:
        return self.request("SetCurrentProgramScene", {"sceneName": scene_name})

    def get_input_mute(self, input_name: str) -> bool:
        data = self.request("GetInputMute", {"inputName": input_name})
        return bool(data.get("inputMuted", False))

    def set_input_mute(self, input_name: str, muted: bool) -> dict[str, Any]:
        return self.request("SetInputMute", {"inputName": input_name, "inputMuted": bool(muted)})

    def get_input_audio_monitor_type(self, input_name: str) -> str:
        data = self.request("GetInputAudioMonitorType", {"inputName": input_name})
        return str(data.get("monitorType", ""))

    def set_scene_item_transform(
        self,
        scene_name: str,
        scene_item_id: int,
        transform: dict[str, Any],
    ) -> dict[str, Any]:
        return self.request(
            "SetSceneItemTransform",
            {
                "sceneName": scene_name,
                "sceneItemId": int(scene_item_id),
                "sceneItemTransform": dict(transform),
            },
        )

    def start_record(self) -> dict[str, Any]:
        return self.request("StartRecord")

    def stop_record(self) -> dict[str, Any]:
        return self.request("StopRecord")
