# arkui_daemon

Build against the **same Oniro platform build as the guest**. The platform's native
`uitest` target supplies the accessibility controller objects and the generated GN
flags. The script only reads the platform tree; it writes into this directory's
`build/{arm64,x86_64}/`. Once the platform libraries and generated headers exist,
missing UiTest archives can be built privately from the same GN rules. The API 26
accessibility controller is compiled with a local callback-lifetime fix so an
IPC notification arriving after a client disconnects cannot use its old stack.

```sh
OHOS_ROOT=/data2/syang75/openharmony-oniro ./build.sh arm64 x86_64
```

The command on the guest is `arkui_daemon TOKEN_FILE [PORT [BIND_IP]]`.
The default is `127.0.0.1:19527`. For QEMU user networking, bind to the **guest
NIC** (e.g. `10.0.2.15`), with a separate loopback host forward per slot, e.g.
`hostfwd=tcp:127.0.0.1:22200-:19527`. A guest-loopback listener instead works
with a one-time `hdc fport`. Run under the guest's test shell identity. Use a
private file containing a slot-specific random token (at least 32 characters).
The campaign supplies its value in `ARKUI_DAEMON_TOKEN` and its host port in
`ARKUI_DAEMON_PORT`.

The host sends one UTF-8 JSON object per line on a persistent TCP connection.
Every request includes `token` and `op`. The reply contains either `result` or
`error`. The daemon does not retry input. Multiple connections can overlap a
full accessibility dump with a WMS probe; per-window WMS requests remain serial
because ArkUI shares their reply channel.

| Operation | Request / result |
| --- | --- |
| `ping` | Returns `"pong"`. |
| `probe_fused` | `bundle`, `include_runtime`, `include_inspector`; returns `win_id, in_foreground, fe_raw, nav_raw, ov_raw, insp_raw`. WMS SA 4606 writes directly to a memfd. For inspector reads, `window` supplies the matched accessibility root’s physical page, ability and visible pixel rectangle. A mismatched focus or nonrectangular occlusion requires a full layout. |
| `dump_layout`, `display_size` | Returns the usual UiTest tree or the default display's pixel dimensions. Accessibility IPC stays connected while a UI client is present. |
| `input` | `action` contains `kind` and the coordinates, velocity, text or key tokens for the action. Click, long click, swipe, key, back and text use UiTest's native driver in-process. |
| `windows` | Returns the WMS table; optional `bundle` adds live target PID information. |
| `shell` | `cmd`, optional `timeout_s`; returns `exit_code, output`. This operation deliberately runs a guest shell. |
| `crashes` | `since_ts` (guest epoch seconds), `bundle`, optional `log_since`; returns separate `files` and `hilog` results. Reads faultlogger metadata and the hilog buffer; attribution, deduplication and evidence storage are host-side. |

Screenshots and evidence file transfers still use HDC. Low-level raw-event lists
use guest `uinput` via the socket. None of these are part of fused probes or
accessibility reads. If initial daemon connection fails the campaign uses HDC;
a lost reply to an already dispatched input is an error, not a request to replay it.

For a repeatable latency check, focus the desired app, put the two campaign
runner modules and current packages on `PYTHONPATH`, set the slot's
`TRACK_SERVER_PORT` and daemon environment variables, then run
`python benchmark.py HDC_TARGET BUNDLE` on the emulator host. The output is
JSONL with individual warm observation times and their median for each arm.
