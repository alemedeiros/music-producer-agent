"""Unit tests for obs.py (CoreAudio mapper, profile/scene generators, scrcpy, RFC 6455 v5 client)."""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
BIN_CLI = REPO_ROOT / "bin" / "music-producer-agent"
sys.path.insert(0, str(REPO_ROOT / "src"))

from logic_pro_agent.obs import (
    OBSWebSocketClient,
    OBSWebSocketError,
    OP_HELLO,
    OP_IDENTIFIED,
    OP_IDENTIFY,
    OP_REQUEST,
    OP_REQUEST_RESPONSE,
    build_coreaudio_input_settings,
    build_scrcpy_camera_cmd,
    compute_obs_auth_secret,
    coreaudio_channel_key,
    generate_scene_collection,
    generate_vertical_basic_ini,
    sanitize_device_name,
    write_with_backup,
)

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class _MockOBSServer:
    """Minimal pure-stdlib RFC 6455 + obs-websocket v5 mock server on 127.0.0.1:0."""

    def __init__(self, *, password: str = "test-secret-pass") -> None:
        self.password = password
        self.salt = "mock-salt-value"
        self.challenge = "mock-challenge-value"
        self.requests: list[tuple[str, dict]] = []
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self.port = self._sock.getsockname()[1]
        self._sock.listen(4)
        self._stop = False
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop = True
        try:
            self._sock.close()
        except OSError:
            pass
        self._thread.join(timeout=2.0)

    def _recv_exact(self, conn: socket.socket, n: int) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            chunk = conn.recv(n - len(buf))
            if not chunk:
                raise EOFError("client disconnected")
            buf.extend(chunk)
        return bytes(buf)

    def _recv_frame(self, conn: socket.socket) -> tuple[int, bytes]:
        b1, b2 = self._recv_exact(conn, 2)
        opcode = b1 & 0x0F
        masked = bool(b2 & 0x80)
        length = b2 & 0x7F
        if length == 126:
            length = struct.unpack("!H", self._recv_exact(conn, 2))[0]
        elif length == 127:
            length = struct.unpack("!Q", self._recv_exact(conn, 8))[0]
        mask_key = self._recv_exact(conn, 4) if masked else b""
        payload = self._recv_exact(conn, length)
        if masked:
            payload = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))
        return opcode, payload

    def _send_frame(self, conn: socket.socket, opcode: int, payload: bytes) -> None:
        length = len(payload)
        header = bytearray([0x80 | opcode])
        if length < 126:
            header.append(length)
        elif length < 65536:
            header.append(126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(127)
            header.extend(struct.pack("!Q", length))
        conn.sendall(bytes(header) + payload)

    def _send_json(self, conn: socket.socket, obj: dict) -> None:
        self._send_frame(conn, 0x1, json.dumps(obj).encode("utf-8"))

    def _handle_client(self, conn: socket.socket) -> None:
        try:
            raw = bytearray()
            while b"\r\n\r\n" not in raw:
                chunk = conn.recv(4096)
                if not chunk:
                    return
                raw.extend(chunk)
            header_text = raw[: raw.index(b"\r\n\r\n")].decode("iso-8859-1")
            ws_key = ""
            for line in header_text.split("\r\n")[1:]:
                if line.lower().startswith("sec-websocket-key:"):
                    ws_key = line.split(":", 1)[1].strip()
            accept = base64.b64encode(hashlib.sha1((ws_key + _WS_GUID).encode("ascii")).digest()).decode("ascii")
            conn.sendall(
                (
                    "HTTP/1.1 101 Switching Protocols\r\n"
                    "Upgrade: websocket\r\n"
                    "Connection: Upgrade\r\n"
                    f"Sec-WebSocket-Accept: {accept}\r\n"
                    "\r\n"
                ).encode("ascii")
            )

            self._send_json(
                conn,
                {
                    "op": OP_HELLO,
                    "d": {
                        "obsWebSocketVersion": "5.5.0",
                        "rpcVersion": 1,
                        "authentication": {
                            "challenge": self.challenge,
                            "salt": self.salt,
                        },
                    },
                },
            )

            op, payload = self._recv_frame(conn)
            if op != 0x1:
                return
            ident = json.loads(payload.decode("utf-8"))
            if ident.get("op") != OP_IDENTIFY:
                return
            expected_auth = compute_obs_auth_secret(self.password, self.salt, self.challenge)
            if ident["d"].get("authentication") != expected_auth:
                # Close with obs-websocket auth failure code 4009
                self._send_frame(conn, 0x8, struct.pack("!H", 4009) + b"Authentication failed")
                return

            self._send_json(conn, {"op": OP_IDENTIFIED, "d": {"negotiatedRpcVersion": 1}})

            while True:
                op, payload = self._recv_frame(conn)
                if op == 0x8:
                    return
                if op == 0x9:
                    self._send_frame(conn, 0xA, payload)
                    continue
                if op != 0x1:
                    continue
                msg = json.loads(payload.decode("utf-8"))
                if msg.get("op") != OP_REQUEST:
                    continue
                d = msg["d"]
                req_type = d["requestType"]
                req_id = d["requestId"]
                req_data = d.get("requestData") or {}
                self.requests.append((req_type, req_data))

                # Send a Ping before responding on GetSceneList to exercise auto-Pong handling.
                if req_type == "GetSceneList":
                    self._send_frame(conn, 0x9, b"hb")
                    resp_data = {
                        "currentProgramSceneName": "Full Camera",
                        "scenes": [
                            {"sceneName": "Full Camera", "sceneIndex": 0},
                            {"sceneName": "Cropped Detail", "sceneIndex": 1},
                            {"sceneName": "ExtraPadding-" + ("x" * 120), "sceneIndex": 2},
                        ],
                    }
                elif req_type == "SetCurrentProgramScene":
                    resp_data = {}
                elif req_type == "GetInputMute":
                    resp_data = {"inputMuted": True}
                elif req_type == "SetInputMute":
                    resp_data = {}
                elif req_type == "GetInputAudioMonitorType":
                    resp_data = {"monitorType": "OBS_MONITORING_TYPE_MONITOR_AND_OUTPUT"}
                elif req_type == "SetSceneItemTransform":
                    resp_data = {}
                elif req_type == "StartRecord":
                    resp_data = {}
                elif req_type == "StopRecord":
                    resp_data = {"outputPath": "/tmp/mock-recording.mov"}
                else:
                    self._send_json(
                        conn,
                        {
                            "op": OP_REQUEST_RESPONSE,
                            "d": {
                                "requestType": req_type,
                                "requestId": req_id,
                                "requestStatus": {"result": False, "code": 204, "comment": "Unknown request"},
                            },
                        },
                    )
                    continue

                self._send_json(
                    conn,
                    {
                        "op": OP_REQUEST_RESPONSE,
                        "d": {
                            "requestType": req_type,
                            "requestId": req_id,
                            "requestStatus": {"result": True, "code": 100},
                            "responseData": resp_data,
                        },
                    },
                )
        except (EOFError, OSError):
            return
        finally:
            conn.close()

    def _serve(self) -> None:
        while not self._stop:
            try:
                conn, _ = self._sock.accept()
            except OSError:
                break
            t = threading.Thread(target=self._handle_client, args=(conn,), daemon=True)
            t.start()


class TestOBSMappingAndGenerators(unittest.TestCase):
    def test_sanitize_device_name_rules(self) -> None:
        self.assertEqual(sanitize_device_name("USB Audio: Line-In_1 (Pro)!"), "USB_Audio__Line_In_1_Pro")
        af_uid = "AppleUSBAudioEngine:ARTURIA:Audiofuse Studio:0000000000000001:1,2"
        self.assertEqual(
            sanitize_device_name(af_uid),
            "ppleUSBAudioEngine_ARTURIA_Audiofuse_Studio_0000000000000001_12",
        )
        long_name = "PREFIX-" + ("A" * 50) + ":B-C_D" + "!!" + "1234567890"
        expected_tail = long_name[-64:]
        expected = "".join(ch if ch.isalnum() else ("_" if ch in "-_: " else "") for ch in expected_tail)
        self.assertEqual(sanitize_device_name(long_name), expected)
        self.assertLessEqual(len(sanitize_device_name(long_name)), 64)

    def test_coreaudio_channel_keys_and_downmix_disabled(self) -> None:
        key = coreaudio_channel_key("Studio Interface: 1-2", 2)
        self.assertEqual(key, "output-Studio_Interface__1_2-2")
        af_key = coreaudio_channel_key(
            "AppleUSBAudioEngine:ARTURIA:Audiofuse Studio:0000000000000001:1,2", 1
        )
        self.assertEqual(af_key, "output-ppleUSBAudioEngine_ARTURIA_Audiofuse_Studio_0000000000000001_12-1")
        with self.assertRaises(ValueError):
            coreaudio_channel_key("Studio Interface", 0)
        settings = build_coreaudio_input_settings("Studio Interface: 1-2", [1, 2], device_id="dev-uid-01")
        self.assertEqual(settings["device_id"], "dev-uid-01")
        self.assertIs(settings["enable_downmix"], False)
        self.assertEqual(settings["output-Studio_Interface__1_2-1"], 0)
        self.assertEqual(settings["output-Studio_Interface__1_2-2"], 1)

        mapped = build_coreaudio_input_settings("Loopback", {3: 0, 4: 1})
        self.assertEqual(mapped["output-Loopback-3"], 0)
        self.assertEqual(mapped["output-Loopback-4"], 1)

    def test_generate_vertical_basic_ini(self) -> None:
        ini = generate_vertical_basic_ini(rec_path="/tmp/recordings")
        for expected in (
            "BaseCX=1080",
            "BaseCY=1920",
            "OutputCX=1080",
            "OutputCY=1920",
            "FPSCommon=30",
            "SampleRate=48000",
            "ChannelSetup=Stereo",
            "RecFormat2=hybrid_mov",
            "RecEncoder=vt_h264_hw",
            "FilePath=/tmp/recordings",
        ):
            self.assertIn(expected, ini)

    def test_generate_scene_collection(self) -> None:
        doc = generate_scene_collection(
            "Vertical Studio",
            camera_source="USB Cam",
            audio_source="Main Interface",
            audio_channels=(1, 2),
        )
        self.assertEqual(doc["canvas_width"], 1080)
        self.assertEqual(doc["canvas_height"], 1920)
        self.assertEqual(len(doc["scene_order"]), 3)
        audio_src = next(s for s in doc["sources"] if s["name"] == "Main Interface")
        self.assertIs(audio_src["settings"]["enable_downmix"], False)
        self.assertIn("output-Main_Interface-1", audio_src["settings"])
        self.assertIn("output-Main_Interface-2", audio_src["settings"])

    def test_write_with_backup_preserves_first_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "basic.ini"
            target.write_text("original-v1\n", encoding="utf-8")

            r1 = write_with_backup(target, "updated-v2\n")
            self.assertTrue(r1["backup_created"])
            bak = Path(r1["backup_path"])
            self.assertEqual(bak.name, "basic.ini.pre-agent.bak")
            self.assertEqual(bak.read_text(encoding="utf-8"), "original-v1\n")
            self.assertEqual(target.read_text(encoding="utf-8"), "updated-v2\n")

            r2 = write_with_backup(target, "updated-v3\n")
            self.assertFalse(r2["backup_created"])
            self.assertEqual(bak.read_text(encoding="utf-8"), "original-v1\n")
            self.assertEqual(target.read_text(encoding="utf-8"), "updated-v3\n")

    def test_build_scrcpy_camera_cmd(self) -> None:
        cmd = build_scrcpy_camera_cmd(serial="SERIAL_PLACEHOLDER", camera_facing="back", camera_fps=30)
        self.assertIn("-s", cmd)
        self.assertIn("SERIAL_PLACEHOLDER", cmd)
        self.assertIn("--video-source=camera", cmd)
        self.assertIn("--capture-orientation=90", cmd)
        self.assertIn("--no-audio", cmd)
        self.assertIn("--camera-facing=back", cmd)
        with self.assertRaises(ValueError):
            build_scrcpy_camera_cmd(capture_orientation=45)


class TestOBSWebSocketClient(unittest.TestCase):
    def setUp(self) -> None:
        self.server = _MockOBSServer(password="mock-ws-pass-123")
        self.server.start()

    def tearDown(self) -> None:
        self.server.stop()

    def test_all_v5_rpcs_and_large_frame_and_ping_pong(self) -> None:
        with OBSWebSocketClient("127.0.0.1", self.server.port, password="mock-ws-pass-123") as client:
            scenes = client.get_scene_list()
            self.assertEqual(scenes["currentProgramSceneName"], "Full Camera")
            self.assertEqual(len(scenes["scenes"]), 3)

            client.set_current_program_scene("Cropped Detail")
            self.assertTrue(client.get_input_mute("Audio Interface"))
            client.set_input_mute("Audio Interface", False)
            mon = client.get_input_audio_monitor_type("Audio Interface")
            self.assertEqual(mon, "OBS_MONITORING_TYPE_MONITOR_AND_OUTPUT")
            client.set_scene_item_transform("Full Camera", 1, {"positionX": 10.0, "scaleX": 1.2})
            client.start_record()
            stop = client.stop_record()
            self.assertEqual(stop["outputPath"], "/tmp/mock-recording.mov")

        seen = [name for name, _ in self.server.requests]
        self.assertEqual(
            seen,
            [
                "GetSceneList",
                "SetCurrentProgramScene",
                "GetInputMute",
                "SetInputMute",
                "GetInputAudioMonitorType",
                "SetSceneItemTransform",
                "StartRecord",
                "StopRecord",
            ],
        )

    def test_wrong_password_rejected(self) -> None:
        with self.assertRaises(OBSWebSocketError):
            with OBSWebSocketClient("127.0.0.1", self.server.port, password="wrong-password"):
                pass

    def test_missing_password_rejected(self) -> None:
        with self.assertRaises(OBSWebSocketError):
            with OBSWebSocketClient("127.0.0.1", self.server.port, password=""):
                pass


class TestOBSCLI(unittest.TestCase):
    def _run(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([str(BIN_CLI), *args], capture_output=True, text=True, check=False)

    def test_cli_headless_obs_subcommands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            m = self._run("obs", "map-channels", "--device", "Interface: A-B", "--channels", "1,2", "--json")
            self.assertEqual(m.returncode, 0, m.stderr)
            mdata = json.loads(m.stdout)
            self.assertEqual(mdata["sanitized_device"], "Interface__A_B")
            self.assertIs(mdata["settings"]["enable_downmix"], False)

            ini_out = Path(tmp) / "basic.ini"
            p = self._run("obs", "generate-profile", "--out", str(ini_out), "--json")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertTrue(ini_out.is_file())

            sc_out = Path(tmp) / "scenes.json"
            s = self._run("obs", "generate-scenes", "--name", "Demo", "--out", str(sc_out), "--json")
            self.assertEqual(s.returncode, 0, s.stderr)
            self.assertEqual(json.loads(s.stdout)["scene_count"], 3)

            scr = self._run("obs", "scrcpy-cmd", "--orientation", "90", "--json")
            self.assertEqual(scr.returncode, 0, scr.stderr)
            cmd = json.loads(scr.stdout)["cmd"]
            self.assertIn("--video-source=camera", cmd)
            self.assertIn("--no-audio", cmd)


if __name__ == "__main__":
    unittest.main()
