# Forge (v1 development)

Forge generates and evaluates bounded changes without an external LLM. Existing adaptive search supports marked compiler, shader, cache, SIMD, parameter and guarded Python rules. Marker-free sites require reviewed domains. Additional rules include arithmetic progression sums with negative steps and original fallback, plus Clang-typed unsigned power-of-two multiplication, division and modulo.

## Reviewed multi-file experiments

`catalyst.py --v1 forge-plan spec.json --report preview.json` previews the exact proposed patches without executing the target. `forge-run preview.json output-dir --approve-sha256 HASH` verifies the approval digest (canonical compact JSON over spec) and executes locally. The plan has repo (absolute local path), revision (full SHA), kind, transformation, experiment (existing experiment config), max_candidates, max_wall_seconds, policy {max_relative_mad,min_win_fraction}, optional protected_paths (pinned test/validation helpers).

Kinds:

- coupled: transformation {contracts:[{name,kind,current,choices,sites:[{path,line,template}],constraints:{min,max,multiple,bytes_per_unit,max_bytes}}]}. Each site uses exactly one {value} integer placeholder. All sites change together. Use workgroup, buffer_capacity, worker_count, queue_depth, batch_size, tile_size or transfer_chunk. Bounds are reviewed inputs, not inferred device capabilities.
- native_context: transformation {compiler_plan} (the existing native-collect schema). After approval, collect actual Clang ASTs in a private checkout, verify source blob and AST hashes, and propose main-file typed unsigned scalar rewrites and a bounded canonical append-only std::vector allocation hypothesis. Preview marks compiler collection pending.
- functional_repair: transformation {good,paths,signature:{stage,contains}}. Validate the known-good reference itself, then reproduce the original failure twice against it, generate historical restoration patches and require the repaired revision to pass unchanged test and differential checks twice. This is functional repair, not a performance claim.

Conventional test directories and directly referenced test/validation files are protected. List any transitive harness files in protected_paths. Functional repair rejects reference/current differences in protected harness files. Tests and differential validation must be present. Generated patches never apply to the user's checkout. Performance trials establish a validated baseline, enforce timing stability and drift, and independently confirm candidates. No reviewable result is a release approval.

Studio Discovery includes Forge plan review, run, dashboard results and cooperative stop. Cortex supports an approved Forge adapter for bounded optimization. Physical display work still needs CAR/Sentinel's separate physical comparison, and arbitrary semantic, resource-lifetime and synchronization changes are not claimed as supported.
