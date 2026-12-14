# Catalyst SDK — declarative integrations

Any trusted repository can provide .catalyst/experiment.json and .catalyst/mutations.json. Discovery reads committed descriptors; the operator must review them before execution. The experiment descriptor defines build/test/benchmark commands, profiling and validation. The mutation manifest defines reviewed files, built-in rules, exact site domains, constraints, sample policy and budgets. Existing examples are reference contracts. Descriptors cannot bypass correctness or confirmation.

## Generic GPU timestamp producer
Use profiling.gpu.dispatch.command with the {gpu_trace} output path, expected_device, expected_backend and a mandatory objective. The producer writes a JSON document matching the dispatch schema. Legacy catalyst.vulkan.dispatch.v1 remains accepted; catalyst.gpu.dispatch.v1 adds backend (vulkan, d3d11, d3d12, cuda, opencl, metal). Device fields and raw tick intervals use the same strict contract as the existing Vulkan schema: numeric vendor/device/driver/API/queue identifiers, timestamp_valid_bits and timestamp_period_ns. Every event requires available=true, unique sequence, name, groups, start_tick, end_tick, interval_upper_bound_ns and work_items. A backend adapter must supply meaningful and stable identity, genuine device timestamp measurements, and an independently established interval bound. The engine checks matching backend/device, work, sequence, repeated timings and regression thresholds. This is a producer protocol, not an automatic GPU instrumentation layer. It does not prove timestamp authenticity or program equivalence.

## Extension policy
External trusted argv-based workloads and output producers use the existing isolated-checkout and validation paths. No arbitrary Python plugin is imported into Catalyst. New mutation engines, native profiler integrations and custom validation backends need a separately reviewed extension API. The AST rule requires clang++ and a standalone ASCII C++ translation unit, no includes or macros, an explicit unsigned-div marker, and exact unsigned integer division AST. It is deliberately narrow; compilers may already perform the equivalent optimization, so no speedup is assumed.

## Custom exact-line mutations
Add sdk_literal to rules and a literal_variants array to the reviewed mutation manifest. Each entry has path, one-based line, original (exact line without newline), and alternatives (identifier to replacement line). Source must match committed text exactly. The normal composition, independent test, timing, patch hash and export gates apply. No extension code is imported into the engine.

## Supported PGO recipe
Use a committed CMakeLists.txt containing:
```cmake
# catalyst:pgo
set(CATALYST_PGO OFF)
```
The reviewed experiment descriptor adds pgo: {switch_file: "CMakeLists.txt", generate: [argv...], train: [argv...], use: [argv...]}. Each phase is a nonempty array of argv arrays. The normal build commands run when the switch is OFF; the generate, representative training and use/rebuild commands run in the same isolated checkout when ON. The operator must supply compiler-specific flags, profile storage and a valid representative training workload. The cmake_pgo rule changes only the reviewed switch; the exported patch and project recipe must both be retained. A failed phase rejects the candidate; normal correctness tests and independent measurement still run. No automatic compiler-flag inference or proof of profile effectiveness.

## Conservative compiler cache
Discovery may propose installed ccache using reviewed CMake C/C++ launcher arguments. The build_cache object uses kind=ccache, absolute launcher and mode=strict. Catalyst supplies a private config with compiler-content verification and no direct-mode/sloppiness shortcuts, and bypasses ccache for confirmation, parent comparisons and finalists. Stage wall times are recorded. This does not prove cached compiler correctness or a session speedup; measure on real workloads. Two-pass PGO and this cache mode are separately qualified.
