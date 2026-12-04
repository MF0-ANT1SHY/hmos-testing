# Architecture Maintenance Contract

This contract applies to all components and all future changes. Its primary purpose is to keep the system easy to understand, maintain, and extend. A successful test does not justify a violation of this contract.

## 1. Preserve Component Boundaries

Each component SHALL implement only its assigned responsibilities. Core owns the contracts, the semantic primitives, and the single semantic-to-command mapping. Testing Tools own test logic. Providers own device transport. Fleet owns virtual device resource management. Device implementations own device behavior. User glue owns parser implementations, composite operations, waiting policy, device acquisition and scheduling, provider assembly, command-line interfaces, experiments, and end-to-end integration. Fix a defect in the component responsible for it.

## 2. Depend Only on Public Contracts

Testing Tools SHALL depend only on Core contracts, Core data types, the public ArkUI scene API, other Testing Tools, and extension Protocols they declare themselves. Core SHALL use the device transport contract. Providers SHALL implement the device transport contract. Components SHALL NOT depend on private interfaces or implementation details of other components. Tools SHALL NOT depend on device identifiers, connection details, HDC commands, shell access, or Fleet APIs. Only user glue MAY use the Core shell escape hatch. A Tool that needs a capability beyond the semantic primitives SHALL declare it as an extension Protocol that user glue implements and injects.

## 3. Keep Core Minimal and Stable

Core SHALL provide only: the Tool contract, the Parser Protocol and parsed data types, the semantic primitive contract, the device transport contract, standard errors, the single semantic-to-command mapping, a FakeDevice, and the conformance suite. Core SHALL NOT contain parser implementations, composite operations, waiting or polling policy, device acquisition or scheduling, provider loading, device-type branches, tool-specific logic, or Fleet logic. The current suite release targets Core 0.4.0. While Core is on 0.x, any change to a primitive, a parsed data type, or the Tool contract SHALL increment the minor version (for example, 0.4 to 0.5). Patch releases are for compatible fixes only.

## 4. Preserve Device Equivalence

Real devices and virtual devices SHALL provide consistent interfaces, operation semantics, data structures, states, errors, and lifecycle behavior for supported capabilities. Use HarmonyOS standard behavior as the primary reference. Report unsupported capabilities explicitly. Fleet SHALL remain transparent to Core. Eliminate device differences in Providers or device implementations, not in Core.

## 5. Keep Components Independent of the Environment

Components SHALL NOT depend on a specific host, device instance, network topology, SSH configuration, port assignment, file path, or experiment. Supply necessary environment-specific values through explicit configuration at the responsible component boundary. Declare prerequisites and report unmet prerequisites. General-purpose defaults are permitted if documented and configurable where necessary.

## 6. Separate Product Logic from Deployment and Experiments

Users or deployment operators SHALL be responsible for external environment preparation. Keep one-time provisioning, experiment-specific configuration, SSH tunnels, and local setup outside production component logic, unless the operation is an explicit component responsibility. Keep experiment-specific artifacts, benchmark scripts, and experiment configuration outside framework component repositories. End-to-end test infrastructure belongs to the user.

## 7. Make Behavior Explicit and Predictable

Components SHALL NOT perform implicit retries, reconnections, restarts, recovery, or compatibility workarounds. Report failures through standard errors. Preserve the original cause for diagnosis where available. Define necessary state, timing, concurrency, and resource ownership rules in the public contract. Do not change behavior silently.

## 8. Change Contracts Deliberately

When an implementation violates a contract, fix the implementation. Change a contract only after explicit review of the requirement and its effects on consumers. Update affected implementations and tests together. Do not weaken a contract or an acceptance criterion to make a test pass.

## 9. Verify Before Completion

For every change, inspect the affected code and confirm compliance with all applicable rules in this document. Core SHALL pass its unit tests against FakeDevice. Providers SHALL pass the Core conformance suite on a real target before release. Tools SHALL pass unit tests against FakeDevice and Core data types. End-to-end integration is the user's responsibility and is not a release gate for framework components. Do not remove tests, reduce coverage, or conceal failures to obtain a passing result. If compliance or verification is blocked, report the blocker. Do not report completion.

## 10. Component index

The contract version is the Python API version, not a pinned Git revision. The split components target the ranges below; an entry does not certify that a release has passed conformance.

| Repository | Responsibility | Target Core API |
|---|---|---|
| `harmony-device-kit` | Publishes `testing_core` | 0.4.x |
| `hmos-fleet` | Virtual device transport | >=0.4,<0.5 |
| `hmos-testing/arkui-gui-model` | Public ArkUI scene and observation API | >=0.4,<0.5 |
| `hmos-real-device` (separate v0.3 release) | Physical device transport | >=0.3,<0.4 |
| `HarmonyEmulator` | Emulator images and guest behavior | No Python Core dependency |
| `ape-hmos`, `ahafuzz-hmos`, `odin-hmos`, `fastbot2-hmos`, `sapienz-hmos`, `mole-hmos` | Testing tools (also consume the public ArkUI model API) | >=0.4,<0.5 |
