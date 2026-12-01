# Goal: HarmonyOS App Testing Infrastructure v0.2.0

## 1. Mission

Deliver a public v0.2.0 release of the six ported testing tools, Kit, Fleet, and both Emulator variants. Preserve all existing testing-tool functions while reducing the cognitive complexity of the system.

The maintainer must be able to understand the system through component responsibilities and simple, consistent contracts, without understanding all internal implementations.

Priority order: architecture understandability > infrastructure uniformity > developer convenience > long-term extensibility > out-of-the-box usability.

**Core rule: Complexity can exist inside a component. It must not leak across its contract boundary.**

This file defines the target state and acceptance criteria. It does not describe the current implementation. SHALL and SHALL NOT are mandatory. SHOULD is preferred. MAY is permitted.

## 2. Execution instructions for Codex

1. Inspect the available repositories, instructions, existing tests, and deployment environments. Identify the six tools at v0.1.1, Kit, Fleet, the rooted Pura 70 at the HKRC node, and the General and Ascend Emulator baselines (v0.1.0 and v0.1.0-ascend).
2. Establish a baseline of existing tool functions before changing code. Use source code, tests, examples, and available execution results. Record gaps in the baseline; do not silently omit functions.
3. Derive the minimum necessary capability contract from the six tools. Derive the device contract from Kit's actual needs. Define these contracts in code before making changes that depend on them.
4. Refactor the responsible components. Run relevant E2E tests after each change. Use failures to identify contract violations, not to justify cross-layer workarounds.
5. Continue the inspect–change–test cycle until every acceptance criterion is satisfied or a real blocker prevents further progress. Maintain a concise record of evidence, failures, and blockers in a working log or the existing task-tracking mechanism.
6. Run the full acceptance matrix against the final versions. Do not report completion on the basis of partial runs, simulated results, or earlier revisions.

Make independent implementation decisions within these requirements. Do not ask the maintainer to choose routine implementation details. Do not weaken the goal, remove existing tool functions, reduce test coverage, or redefine a failed result as a pass. If an essential decision cannot be made without changing these requirements, record the conflict and request a decision. Continue independent work where possible.

Use only authorized access. Do not expose credentials, private endpoints, or device identifiers in public artifacts. Do not perform destructive operations on shared infrastructure, publish releases, or change remote resources outside granted permissions. Prepare release artifacts if publication is not authorized.

## 3. Target architecture

```mermaid
flowchart TD
    T[Six Testing Tools] --> C[Capability Contract]
    K[Kit] -. implements .-> C
    K --> D[Device Contract]
    R[Real Device Access] -. implements .-> D
    G[Virtual Device Access: General] -. implements .-> D
    A[Virtual Device Access: Ascend] -. implements .-> D
    R --> P[Rooted Pura 70 / HKRC]
    G --> F1[Fleet + General Emulator]
    A --> F2[Fleet + Ascend Emulator]
```

This is a logical architecture, not a required repository or deployment topology. The two virtual device access paths may use the same Fleet. The contracts need not be separate packages or repositories. Kit must see a uniform device abstraction, not Fleet.

## 4. Mandatory component requirements

### 4.1 Testing Tools

- **T-01:** All six tools SHALL migrate to v0.2.0 and preserve all existing testing functions.
- **T-02:** Tools SHALL depend on the capability contract, not the concrete Kit implementation. A replacement that satisfies the contract SHALL NOT require changes to tool business logic.
- **T-03:** Tools SHALL own test strategies, test logic, results, and tool-specific capabilities composed through the public contract.
- **T-04:** Tools MAY use standard capability queries, standard errors, and HarmonyOS App/OS information. Limited knowledge of real versus virtual device type is permitted. Prefer capability-based decisions to device-type decisions.
- **T-05:** Tools SHALL NOT depend on device IDs, connection addresses, IPs, ports, HDC commands or output parsing, Fleet APIs, Emulator launch parameters, or private Kit APIs and data structures.
- **T-06:** Tools SHALL NOT bypass the capability contract to operate devices or compensate for infrastructure defects.

### 4.2 Kit

- **K-01:** Kit SHALL provide only necessary common capabilities derived from actual tool needs. Minimize the public API. Provide both basic operations and necessary common higher-level operations.
- **K-02:** Kit SHALL implement the capability contract and use the device contract. It SHALL centralize common operation complexity: App installation, removal, start and stop; screenshots, input operations, readiness, connection state and error handling, where needed by the tools.
- **K-03:** Kit SHALL use explicit adaptation mechanisms for legitimate device differences. It SHALL NOT repair device behavior that violates the device contract by adding compatibility patches.
- **K-04:** Kit SHALL NOT contain tool-specific special cases or hard-coded information for a particular device instance.
- **K-05:** Kit SHALL NOT know or depend on Fleet APIs, scheduling, launch parameters, or management mechanisms. Kit may request a device and wait for readiness as defined by the device contract.
- **K-06:** Kit SHALL NOT implement test strategies or become a general-purpose testing framework. Do not add speculative capabilities or abstraction layers.

### 4.3 Real device, Fleet and Emulator

- **D-01:** Real device access and Fleet + Emulator SHALL provide interchangeable implementations of the device contract.
- **D-02:** Shared operations SHALL have the same interfaces, parameter and return structures, semantics, data schemas (including UI information), state meanings, error meanings, and acquisition/initialization/use/release lifecycle.
- **D-03:** Each implementation SHALL expose supported capabilities and explicitly report unsupported operations through the standard error model. It SHALL NOT silently simulate success or return fabricated data.
- **D-04:** Fleet SHALL own virtual resource allocation, startup and release. Fleet and Emulator SHALL hide their internal mechanisms from Kit and Tools.
- **D-05:** Device-side implementations SHALL produce contract-compliant data. Kit SHALL NOT normalize a contract violation as a workaround.
- **D-06:** The reference for semantics SHALL be HarmonyOS official specifications first, observed real-device behavior second, and actual test needs third. Pura 70 is a reference instance, not the universal behavioral standard.
- **D-07:** Hardware, internal implementation, performance, and actual test data MAY differ. Different test findings are acceptable when the operation semantics and test acceptance conditions remain valid.

## 5. Contracts

Define both contracts in code using the project's appropriate interface, protocol, type and error mechanisms. Express behavioral definitions through the type system, enums, data structures, precondition checks, and standard error types without relying on interface comments or documentation files. Do not require a new framework or a separate repository.

Each contract SHALL define the following, where applicable:

| Aspect | Required definition |
|---|---|
| API | Names, parameters, return types and data structures |
| Semantics | Observable effects and meaning of results |
| Conditions | Preconditions and postconditions |
| State | Valid states and transitions |
| Capabilities | Supported operations and discovery mechanism |
| Errors | Standard errors, including unsupported capability and unknown outcome |
| Time | Timeout and waiting rules |
| Concurrency | Permitted concurrent operations |
| Ownership | Acquisition, ownership and release of resources |
| Constraints | Forbidden dependencies and behaviors |

When an implementation violates a contract, fix the responsible implementation. Change a contract only after an explicit review of its semantics and impact. Do not introduce hidden compatibility paths. Record contract changes and their reasons. A contract change that weakens this goal requires maintainer approval.

## 6. Failure handling and configuration

- **F-01:** Report failures promptly through standard errors. If an operation's outcome is unknown, report that fact; do not repeat the operation.
- **F-02:** No component SHALL automatically retry failed operations, reconnect a failed connection, restart a failed Emulator, recover a failed device state, or rerun a failed test task.
- **F-03:** Normal initial startup, readiness polling within a defined timeout, and explicit cleanup are permitted when specified by the contract. They SHALL NOT conceal a failure or repeat a failed operation. Preserve the original failure when cleanup also fails.
- **F-04:** Each component SHALL own its internal configuration. Upper layers receive only configuration necessary for their own responsibilities. Integration or deployment configuration belongs outside tool business logic.
- **F-05:** Full diagnostic chains and underlying failure information SHOULD be available by default to maintainers, but full diagnostics may be deferred for v0.2.0. Tool business logic SHALL NOT depend on private diagnostic data. Public artifacts SHALL NOT disclose secrets or private infrastructure details.

## 7. Release scope and interpretation of conflicting requirements

All software components SHALL use v0.2.0 for this release, including both Emulator variants. Components SHALL be independently installable, usable with their declared dependencies, and upgradeable with compatible contracts. Backward compatibility with v0.1.x is not required. Any implementation may be rewritten or removed if existing tool functions and mandatory requirements remain satisfied.

The final interview requires all 18 tool/environment combinations to pass and treats unsupported optional device capabilities as a release blocker. Earlier answers permit different device capability sets and unsupported operations. For this goal, apply the following conservative release interpretation:

- Every capability in the v0.2.0 testing scope SHALL be supported in all three environments, including any capability classified as optional within that scope.
- Derive that scope from all existing functions of all six tools, plus any capabilities committed for v0.2.0. Do not remove or relabel an existing or committed capability to obtain a pass.
- Capabilities outside the release scope need not be implemented. The contract SHALL still define how unsupported capabilities are reported.
- The earlier preference to complete device conformity where possible does not relax the final mandatory E2E matrix.

This is a proposed reconciliation, not an explicit maintainer decision. Treat it as the working interpretation. If it conflicts with actual project commitments or hardware limitations, report the conflict; do not silently narrow the scope or waive a release gate.

Full user documentation, full developer architecture documentation, complete diagnostics, and independent contract-test suites are not mandatory for v0.2.0. No requirement exists for identical performance, identical test findings, full HarmonyOS capability coverage, or removal of all internal technical debt.

## 8. Acceptance criteria

### 8.1 Functional acceptance — mandatory automated E2E

Execute all six tools against each of the three actual target environments with the final v0.2.0 components. Each cell represents the full applicable E2E suite, not a single launch or smoke test.

| Tool | Pura 70 / HKRC | General Emulator | Ascend Emulator |
|---|---|---|---|
| `harmony-ape` (`tools/ape-hmos`) | PASS | PASS | PASS |
| `harmony-ahatest` (`tools/ahafuzz-hmos`) | PASS | PASS | PASS |
| `fastbot2-harmony` (`tools/fastbot2-hmos`) | PASS | PASS | PASS |
| `harmonymole` (`tools/mole-hmos`) | PASS | PASS | PASS |
| `sapienz-harmony` (`tools/sapienz-hmos`) | PASS | PASS | PASS |
| `odin-hos` (`tools/odin-hmos`) | PASS | PASS | PASS |

- **A-01:** All 18 cells SHALL pass. Every existing tool function and every committed release capability SHALL have E2E coverage in each target environment. Include relevant negative paths, such as unsupported out-of-scope capability, timeout and operation failure, where feasible within E2E execution.
- **A-02:** Define expected outcomes before executing the acceptance runs. A test tool that correctly detects a defect in a test App can pass its own E2E test. Do not require identical test findings across devices.
- **A-03:** Tests SHALL exercise the actual target integration path, including Fleet for virtual devices. Mocks, skipped tests, expected failures, unavailable targets, and unexecuted cases SHALL NOT count as acceptance passes for required behavior.
- **A-04:** Retain actual test commands, target variants, revision identifiers, exit status and result locations so that the results can be reproduced. Redact sensitive connection information from public evidence. Do not mark a cell PASS without evidence for its required cases.

E2E is the only mandatory test/verification method selected by the maintainer. Independent contract tests, automated architecture checks and formal human code review are not additional mandatory release deliverables. Codex may use targeted tests or code inspection during implementation. E2E success alone does not prove that forbidden code patterns are absent; do not claim otherwise.

### 8.2 Release gates — all mandatory

- [x] All six tools are migrated and retain all existing functions.
- [x] Both code contracts are defined and the mandatory component requirements are satisfied.
- [x] Kit has no tool-specific special cases.
- [x] Kit has no device-instance hard coding.
- [x] Kit has no dependency on Fleet-specific APIs or management mechanisms.
- [x] No prohibited cross-layer dependencies remain, including direct device access from Tools.
- [x] No implicit retry or recovery logic remains.
- [x] No compatibility patch conceals a contract violation.
- [x] All 18 automated E2E combinations pass with the final revisions.
- [x] All declared supported functions pass, and no capability within the v0.2.0 scope (including optional capabilities in that scope) remains unsupported.
- [x] All software components are versioned v0.2.0 and can be delivered independently with declared dependencies.
- [x] A concise, accurate system architecture diagram is ready for the maintainer.

The checklist combines explicit final release blockers with mandatory requirements from earlier answers. It does not require a separate formal architecture audit or report. An unchecked or unknown gate is not a pass.

## 9. Definition of done and stopping rules

**DONE:** All mandatory requirements and release gates are satisfied; the final automated E2E matrix is 18/18 PASS; and the concise architecture diagram reflects the delivered system. Release artifacts are ready for public delivery. Publish only when explicitly authorized and when required access is available.

**BLOCKED:** An external dependency, unavailable target, missing access, hardware limitation, or unresolved requirement conflict prevents progress. Record the exact blocker, attempted actions, evidence, affected acceptance criteria, and minimum action needed from the maintainer. Continue other independent work if possible. Never report BLOCKED as DONE.

Do not stop because individual components compile, a smoke test passes, or most matrix cells pass. Do not continue unrelated refactoring once the acceptance criteria are satisfied. Do not modify this goal to make the implementation pass.

Final handoff: provide the concise architecture diagram and a brief completion status with the actual E2E matrix result, evidence locations, any deferred nonmandatory items, and any remaining blockers. This is a status summary, not a requirement for a separate full architecture or code-change report.
