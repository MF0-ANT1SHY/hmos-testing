# Device Providers

Providers implement `testing_core.DeviceProvider` (`acquire` / `release`) and return a `ManagedDevice` lease. Providers own transport, locking, and capability probing; they do **not** contain test logic or parsing.

## 1. Physical Devices (`hmos-real-device`)

Use `hmos_real_device.create_provider` to manage one or more physical HarmonyOS devices connected via local `hdc` or over an SSH tunnel.

```python
from hmos_real_device import create_provider

# Single local device (or set HMOS_REAL_DEVICE_UDID env var)
provider = create_provider({
    "udid": "ABC123456789",
    "hdc_bin": "hdc",
})

# Remote device accessed over SSH tunnel
provider = create_provider({
    "devices": [
        {
            "id": "pura-01",
            "udid": "ABC123456789",
            "ssh_host": "lab-host",
            "remote_hdc_port": 8710,
            "hdc_bin": "hdc",
        }
    ],
    "lock_dir": "~/.cache/hmos-real-device/locks",
})
```

### Configuration Options (`RealDeviceProvider`)

| Option | Description | Default |
|---|---|---|
| `udid` | Device UDID (falls back to `HMOS_REAL_DEVICE_UDID`) | — |
| `devices` | List of device dicts (`id`, `udid`, `hdc_bin`, `ssh_host`, `remote_hdc_port`, `hdc_server`, `screen_size`, `has_hw_pmu`, `has_uinput`) | — |
| `hdc_bin` | Path to `hdc` binary | `"hdc"` |
| `lock_dir` | Directory for exclusive per-device file locks | `~/.cache/hmos-real-device/locks` |

## 2. Virtual Emulators (`hmos-fleet`)

Use `hmos_fleet.create_general_provider` (General x86/ARM emulator) or `hmos_fleet.create_ascend_provider` (Ascend emulator) to lease ephemeral virtual instances managed by `hmos-fleet`.

```python
from hmos_fleet import create_general_provider, create_ascend_provider

# Local fleet
provider = create_general_provider({
    "fleet_bin": "hmos-fleet",
    "hdc_bin": "/path/to/hdc",
})

# Remote fleet over SSH
provider = create_ascend_provider({
    "ssh_host": "emulator-server",
    "fleet_bin": "/home/user/.local/bin/hmos-fleet",
    "hdc_bin": "/path/to/hdc",
    "half_res": False,
})
```

### Configuration Options (`VirtualDeviceProvider`)

| Option | Description | Default |
|---|---|---|
| `ssh_host` | Optional SSH host where `hmos-fleet` runs | `""` (local) |
| `fleet_bin` | Path to `hmos-fleet` CLI | `"hmos-fleet"` |
| `hdc_bin` | Path to `hdc` binary | `"/data3/syang75/weaver-emulator/hdc"` |
| `smp` / `mem_mb` | Optional vCPU count / RAM (MB) override | fleet default |
| `half_res` | Request half-resolution virtual display | `False` |
| `purge_on_release` | Destroy non-pool instance on release | `True` |

## Capabilities & Device Equivalence

Each leased `ManagedDevice` exposes `capabilities() -> DeviceCapabilities` with a `frozenset[DeviceFeature]`:

- `SHELL`, `INSTALL_PACKAGE`, `FILE_TRANSFER`, `REVERSE_PORT`, `SCREENSHOT`
- `UI`, `UINPUT`, `HILOG`, `FAULTLOGGER_DIR`
- `PROC_COUNTERS`, `HW_PMU`, `KERNEL_UPROBES`

Unsupported capabilities **never** silently fall back—calling an unsupported primitive raises `UnsupportedCapabilityError`. For example, virtual emulator leases currently report `FAULTLOGGER_DIR` as unsupported until the guest crash archive is verified; use `HILOG` or an injected crash-collection extension when running on emulators.

## Verifying a Provider with the Conformance Suite

`testing_core` ships a reusable conformance suite (`testing_core.conformance`) that validates transport semantics (`shell`, `push`/`pull`, `install`, `screenshot`, `bind_reverse_port`, capability enforcement, and `release`) against any `DeviceProvider`:

```python
from testing_core.conformance import run_conformance
from hmos_real_device import create_provider

provider = create_provider({"udid": "YOUR_DEVICE_UDID"})
run_conformance(provider)
```
