# Getting Started

## Prerequisites

- Python **3.10+**
- `hdc` (HarmonyOS Device Connector) for physical or virtual targets
- Access to either a HarmonyOS device (`hmos-real-device`) or a running emulator fleet (`hmos-fleet` / `HarmonyEmulator`)

## Installation

Install `testing-core`, the provider(s) you need, and whichever testing tool(s) you want to run. The v0.4 Python suite targets `testing-core>=0.4,<0.5`. The physical-device provider is a separate v0.3 release and requires a separate environment.

```bash
# 1. Core contracts
pip install "testing-core @ git+https://github.com/MF0-ANT1SHY/harmony-device-kit.git@v0.4.0"

# 2. Shared ArkUI model and virtual device provider
pip install "arkui-gui-model @ git+https://github.com/MF0-ANT1SHY/hmos-testing.git@v0.4.0#subdirectory=arkui-gui-model"
pip install "hmos-fleet @ git+https://github.com/MF0-ANT1SHY/hmos-fleet.git@v0.4.0"

# 3. Testing tools (install the ones you need)
pip install "harmony-ape @ git+https://github.com/MF0-ANT1SHY/ape-hmos.git@v0.4.0"
pip install "odin-hos @ git+https://github.com/MF0-ANT1SHY/odin-hmos.git@v0.4.0"
pip install "ahatest-harmony @ git+https://github.com/MF0-ANT1SHY/ahafuzz-hmos.git@v0.4.0"
pip install "fastbot2-harmony @ git+https://github.com/MF0-ANT1SHY/fastbot2-hmos.git@v0.4.0"
pip install "sapienz-harmony @ git+https://github.com/MF0-ANT1SHY/sapienz-hmos.git@v0.4.0"
pip install "harmonymole @ git+https://github.com/MF0-ANT1SHY/mole-hmos.git@v0.4.0"
```

> **Note:** `ahatest-harmony` depends on `harmony-ape>=0.4,<0.5`. `odin-hos` has an optional `[ape]` extra if you use its APE trace producer.

## Minimal End-to-End Example

A complete run has four steps in your driver script (user glue):

1. Acquire a `ManagedDevice` lease from a provider.
2. Wrap it in `testing_core.Device(lease)`.
3. Install the app (if not already installed) and construct a `Target` and `Budget`.
4. Call `<tool>.run(device, parsers, target, budget, out_dir, extensions)` and always release the lease in a `finally` block.

```python
from pathlib import Path
from testing_core import Budget, Device, Target
from hmos_fleet import create_general_provider
import ape

from my_parsers import HarmonyParser  # see Writing-Parsers-and-Glue

provider = create_general_provider({"fleet_bin": "hmos-fleet", "hdc_bin": "hdc"})
lease = provider.acquire(ttl_s=1800, timeout_s=60.0)
try:
    device = Device(lease)
    device.install_package(Path("app-entry.hap"))

    result = ape.run(
        device=device,
        parsers=HarmonyParser(),
        target=Target(
            bundle_name="com.example.demo",
            ability_name="EntryAbility",
            module_name="entry",
        ),
        budget=Budget(duration_s=300.0, max_steps=200),
        out_dir=Path("runs/ape-demo"),
        extensions=None,
    )
    print(f"Executed {result.steps} steps, crashes: {len(result.crashes)}")
finally:
    provider.release(lease)
    provider.close()
```

## Offline Dry Run with `FakeDevice`

Before touching hardware, you can test your parser and glue script offline using `testing_core.FakeDevice`:

```python
from pathlib import Path
from testing_core import Budget, Device, FakeDevice, ShellResult, Target
import ape

def fake_shell(cmd: str) -> ShellResult:
    if cmd.startswith("uitest dumpLayout"):
        return ShellResult(0, '{"attributes":{"type":"WindowScene","bundleName":"com.example.demo","focused":"true","visible":"true","bounds":"[0,0][1080,2340]"},"children":[{"attributes":{"type":"Button","text":"OK","clickable":"true","enabled":"true","visible":"true","bounds":"[100,200][300,300]"}}]}')
    return ShellResult(0, "start ability successfully.")

transport = FakeDevice(shell_handler=fake_shell)
res = ape.run(
    Device(transport),
    HarmonyParser(),
    Target("com.example.demo", "EntryAbility", "entry"),
    Budget(duration_s=10.0, max_steps=5),
    Path("/tmp/ape-dry-run"),
    None,
)
print("Dry run steps:", res.steps)
```
