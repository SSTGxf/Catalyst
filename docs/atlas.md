# Atlas development guide

Atlas is the code-intelligence subsystem: pinned repository inventory, incremental content-addressed SQLite summaries, cross-file binding candidates and native compiler evidence. Run `catalyst.py --v1 index REPO --revision SHA --cache CACHE --report REPORT`. Use `native-collect` first for reviewed Clang translation units; pass its output directory to `index --native-collection` to enrich the graph. `llvm-graph` provides CFG, SSA, dominance, natural loops and conservative pointer origins. `shader-ir` imports textual SPIR-V inventories. Cortex can use the enriched graph after collection; Studio caches file summaries automatically.

Evidence is intentionally conservative: dynamic dispatch, unresolved aliases, lifetime and synchronization proofs, C# semantics and generated build context remain incomplete. Shader lexical candidates are not compiled reflection. No graph authorizes an unsafe rewrite or bypasses independent validation.

The native-collection integration test invokes the real Clang compiler, enriches the pinned index, and rejects altered IR evidence. Cache reuse and invalidation are separately tested against actual Git revisions.
