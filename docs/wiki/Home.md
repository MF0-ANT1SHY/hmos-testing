# HMOS Testing Framework

Welcome to the **HMOS Testing** documentation. This framework provides a modular suite of automated GUI and component testing tools for HarmonyOS applications, built around a minimal contract package (`testing_core`) that separates device transport, parsing/glue, and testing algorithms.

## Architecture

```mermaid
flowchart TB
    Glue["User Glue<br/>(Parser implementation, CLI, device acquisition, extensions)"]
    Tools["Testing Tools<br/>(APE, Odin, AHATest, Fastbot2, Sapienz, HarmonyMole)"]
    Core["testing_core (0.4.x)<br/>(Semantic primitives, Tool & Parser contracts, FakeDevice)"]
    Providers["Device Providers<br/>(hmos-real-device, hmos-fleet)"]
    Targets["Targets<br/>(Physical HarmonyOS devices, General & Ascend emulators)"]

    Glue --> Tools
    Glue --> Providers
    Tools --> Core
    Core --> Providers
    Providers --> Targets
```

Every testing tool implements the same entry point from `testing_core`:

```python
run(device: SemanticDevice, parsers: Parser, target: Target, budget: Budget, out_dir: Path, extensions) -> RunResult
```

- **`testing_core`** owns the transport contract, semantic primitives, parsed data types, standard errors, `FakeDevice`, and provider conformance suite. It performs no parsing, retries, or device scheduling.
- **Providers** (`hmos-real-device`, `hmos-fleet`) own device leases and low-level transport (`shell`, `install`, `push`, `pull`, `screenshot`, `bind_reverse_port`).
- **Testing Tools** own test generation, exploration, replay, and analysis logic. Any capability beyond the semantic primitives is declared as an explicit extension `Protocol`.
- **User Glue** (your driver script) acquires a device from a provider, supplies a `Parser` implementation, injects any optional tool extensions, and calls `tool.run(...)`.

## Components (v0.4 suite and separate physical provider)

| Repository | Package | Release | Role |
|---|---|---|---|
| `hmos-testing/arkui-gui-model` | `arkui-gui-model` | `v0.4.0` | ArkUI scene modeling and observation |
| `harmony-device-kit` | `testing-core` | `v0.4.0` | Core contracts, `Device`, `FakeDevice`, conformance suite |
| `hmos-real-device` | `hmos-real-device` | `v0.3.0` | Physical HarmonyOS device provider (HDC / SSH tunnel) |
| `hmos-fleet` | `hmos-fleet` | `v0.4.0` | Virtual emulator lease provider (General & Ascend) |
| `HarmonyEmulator` | — | `v0.4.0` | Emulator images and guest runtime |
| `ape-hmos` | `harmony-ape` | `v0.4.0` | Dynamic GUI abstraction & SATA exploration (APE) |
| `odin-hmos` | `odin-hos` | `v0.4.0` | GUI trace replay and bloat/performance comparison (Odin) |
| `ahafuzz-hmos` | `ahatest-harmony` | `v0.4.0` | Want-aware GUI & component testing (AHATest) |
| `fastbot2-hmos` | `fastbot2-harmony` | `v0.4.0` | Model-based RL GUI testing (Fastbot2) |
| `sapienz-hmos` | `sapienz-harmony` | `v0.4.0` | Multi-objective NSGA-II GUI testing (Sapienz) |
| `mole-hmos` | `harmonymole` | `v0.4.0` | Attribute-sensitive reachability & directed replay (HarmonyMole) |

## Documentation Map

- **[Getting Started](Getting-Started)** — Install packages and run your first test.
- **[Device Providers](Device-Providers)** — Set up physical devices, General/Ascend emulators, and run provider conformance checks.
- **[Writing Parsers and Glue](Writing-Parsers-and-Glue)** — Implement `testing_core.Parser` and assemble your test runner.
- **[Tools Guide](Tools-Guide)** — Usage, configuration, and extension Protocols for all 6 testing tools.
