import json
import socketserver
import threading
from unittest.mock import Mock

from arkui_model import DaemonClient, DaemonTransport
from testing_core import DeviceCapabilities, InputAction, InputKind, ShellResult


def test_persistent_rpc_does_not_retry_input_after_lost_reply():
    calls = []

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            for line in self.rfile:
                q = json.loads(line)
                calls.append(q["op"])
                assert q["token"] == "test-token"
                if q["op"] == "input":
                    return
                result = [360, 720] if q["op"] == "display_size" else "pong"
                self.wfile.write(json.dumps({"result": result}).encode() + b"\n")

    # Only one accepted connection; all three RPCs must use it.
    with socketserver.TCPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.handle_request)
        thread.start()
        client = DaemonClient(*server.server_address, "test-token")
        assert client.call("ping") == "pong"
        hdc = Mock()
        hdc.capabilities.return_value = DeviceCapabilities("virtual", frozenset())
        transport = DaemonTransport(client, hdc)
        assert transport.capabilities().screen_size == (360, 720)
        assert transport.perform_input(InputAction(InputKind.BACK)).exit_code != 0
        assert calls == ["ping", "display_size", "input"]
        hdc.shell.assert_not_called()
        thread.join(1)
    # A later operation refused *before* dispatch can safely fall back.
    hdc.shell.return_value = ShellResult(0, "legacy")
    assert transport.shell("echo legacy").output == "legacy"
    hdc.shell.assert_called_once()
