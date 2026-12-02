# Architecture Maintenance Contract

This contract applies to all components and all future changes. Its primary purpose is to keep the system easy to understand, maintain, and extend. A successful test does not justify a violation of this contract.

## 1. Preserve Component Boundaries

Each component SHALL implement only its assigned responsibilities. Testing Tools own test logic. Kit owns common capabilities and device adaptation. Fleet owns virtual device resource management. Device implementations own device behavior. Fix a defect in the component responsible for it.

## 2. Depend Only on Public Contracts

Testing Tools SHALL depend on the Capability Contract. Kit SHALL use the Device Contract. Components SHALL NOT depend on private interfaces or implementation details of other components. Tools SHALL NOT depend on device identifiers, connection details, HDC commands, or Fleet APIs. Tools MAY use declared capabilities and necessary device-type information.

## 3. Keep Kit Minimal and General

Kit SHALL provide only necessary, reusable capabilities through simple public interfaces. Add an abstraction only to satisfy an actual requirement. Kit SHALL NOT contain tool-specific logic, device-instance-specific logic, or Fleet management logic.

## 4. Preserve Device Equivalence

Real devices and virtual devices SHALL provide consistent interfaces, operation semantics, data structures, states, errors, and lifecycle behavior for supported capabilities. Use HarmonyOS standard behavior as the primary reference. Report unsupported capabilities explicitly. Fleet SHALL remain transparent to Kit.

## 5. Keep Components Independent of the Environment

Components SHALL NOT depend on a specific host, device instance, network topology, SSH configuration, port assignment, file path, or experiment. Supply necessary environment-specific values through explicit configuration at the responsible component boundary. Declare prerequisites and report unmet prerequisites. General-purpose defaults are permitted if documented and configurable where necessary.

## 6. Separate Product Logic from Deployment and Experiments

Users or deployment operators SHALL be responsible for external environment preparation. Keep one-time provisioning, experiment-specific configuration, SSH tunnels, and local setup outside production component logic, unless the operation is an explicit component responsibility. Keep experiment-specific artifacts outside public component repositories. Generic deployment utilities and E2E test infrastructure MAY remain separate from production logic.

## 7. Make Behavior Explicit and Predictable

Components SHALL NOT perform implicit retries, reconnections, restarts, recovery, or compatibility workarounds. Report failures through standard errors. Preserve the original cause for diagnosis where available. Define necessary state, timing, concurrency, and resource ownership rules in the public contract. Do not change behavior silently.

## 8. Change Contracts Deliberately

When an implementation violates a contract, fix the implementation. Change a contract only after explicit review of the requirement and its effects on consumers. Update affected implementations and tests together. Do not weaken a contract or an acceptance criterion to make a test pass.

## 9. Verify Before Completion

For every change, inspect the affected code and confirm compliance with all applicable rules in this document. Run the relevant automated E2E tests. Before a release, run the full required E2E matrix and confirm that all release gates are satisfied. Do not remove tests, reduce coverage, or conceal failures to obtain a passing result. If compliance or verification is blocked, report the blocker. Do not report completion.

