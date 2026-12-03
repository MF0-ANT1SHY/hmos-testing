"""Persistent JSON-lines transport. A lost reply never causes an input to be replayed."""
import json
import math
import socket
import threading
from dataclasses import asdict, replace

from testing_core import Device, InputKind, ShellResult
from testing_core.inputs import key_tokens

from .runtime import ShellArkUIProbe, signal_from_sections


class DaemonError(RuntimeError):
    pass


class DaemonUnavailable(ConnectionError):
    """No connection was established; it is safe to use HDC for this operation."""


class DaemonClient:
    def __init__(self, host, port, token):
        self.address = (host, port)
        self.token = token
        self._socket = self._reader = None
        self._lock = threading.Lock()

    def close(self):
        if self._reader:
            self._reader.close()
            self._socket.close()
            self._reader = self._socket = None

    def call(self, op, *, timeout=30, **params):
        with self._lock:
            if self._socket is None:
                try:
                    self._socket = socket.create_connection(self.address, timeout=min(1, timeout))
                except OSError as exc:
                    raise DaemonUnavailable(str(exc)) from exc
                self._socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                self._reader = self._socket.makefile("rb")
            self._socket.settimeout(timeout)
            try:
                data = json.dumps(dict(params, op=op, token=self.token)).encode()
                self._socket.sendall(data + b"\n")
                line = self._reader.readline(128 << 20)
                if not line.endswith(b"\n"):
                    raise ConnectionError("incomplete daemon reply")
                reply = json.loads(line)
            except (OSError, ValueError):
                self.close()
                raise
            if "error" in reply:
                raise DaemonError(reply["error"])
            return reply["result"]


class DaemonArkUIProbe(ShellArkUIProbe):
    def __init__(self, device, client):
        super().__init__(device)
        self.client = client

    def probe_fused(self, target_bundle, *, include_runtime=True, include_inspector=True):
        if not (include_runtime or include_inspector):
            return None, ""
        try:
            raw = self.client.call("probe_fused", bundle=target_bundle, include_runtime=include_runtime,
                                   include_inspector=include_inspector, timeout=8)
        except OSError:
            return super().probe_fused(target_bundle, include_runtime=include_runtime,
                                       include_inspector=include_inspector)
        except DaemonError:
            return None, ""
        if not raw["in_foreground"] or raw["win_id"] is None:
            return None, ""
        parts = {}
        if include_runtime:
            parts.update(frontend=raw["fe_raw"], navigation=raw["nav_raw"], overlay=raw["ov_raw"])
        if include_inspector:
            parts["inspector"] = raw["insp_raw"]
        signal, inspector = signal_from_sections(target_bundle, raw["win_id"], parts, include_runtime)
        if signal is not None and include_inspector:
            window = raw["window"]
            signal = replace(signal, viewport=tuple(window["viewport"]), physical_page=window["page"],
                             physical_ability=window["ability"])
        return signal, inspector


class DaemonTransport:
    """Delegate file transfer to HDC; use native RPCs for the hot path."""
    def __init__(self, client, hdc):
        self.client = client
        self.hdc = hdc
        size = client.call("display_size")
        if len(size) != 2 or min(size) <= 1:
            raise DaemonError(f"invalid display size: {size}")
        self._caps = replace(hdc.capabilities(), screen_size=tuple(size))

    def capabilities(self):
        return self._caps

    def __getattr__(self, name):
        return getattr(self.hdc, name)

    def shell(self, command, *, timeout_s=30.0):
        try:
            res = self.client.call("shell", cmd=command, timeout_s=math.ceil(timeout_s), timeout=timeout_s+1)
        except DaemonUnavailable:
            return self.hdc.shell(command, timeout_s=timeout_s)
        except (OSError, DaemonError) as exc:
            return ShellResult(1, str(exc))
        return ShellResult(**res)

    def dump_layout(self):
        try:
            layout = self.client.call("dump_layout")
        except OSError:
            return Device(self.hdc).dump_layout()
        except DaemonError as exc:
            return ShellResult(1, str(exc))
        return ShellResult(0, json.dumps(layout, separators=(",", ":"), ensure_ascii=False))

    def perform_input(self, action):
        if action.kind == InputKind.RAW_EVENTS:
            # Raw down/move/up sequences use uinput rather than synthesized UiTest gestures.
            return Device(self).perform_input(action)
        payload = asdict(action)
        if action.kind == InputKind.KEY:
            payload["keys"] = key_tokens(action.key)
        try:
            self.client.call("input", action=payload)
        except DaemonUnavailable:
            return Device(self.hdc).perform_input(action)
        except (OSError, DaemonError) as exc:
            return ShellResult(1, str(exc))
        return ShellResult(0, "")
