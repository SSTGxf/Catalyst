# Local physical validation development workflow

Do not run on a shared desktop, important save, online multiplayer or elevated application. Use a trusted offline test copy and actual game EXE. This branch is not release qualified.

The development CLI separates capture, analysis and acceptance. `python tools/catalyst_v1.py --help` lists commands. First record a reviewed replay with existing CAR (see runtime.md). Sidecar replay requires a local config with game/game_args/game_sha256, sidecar/sidecar_args/sidecar_sha256, presentmon/presentmon_sha256, and integer sidecar_warmup. All paths must refer to trusted local EXEs. Use the sidecar's documented CLI; whole-token {hwnd}, {trace} and {stop_event} placeholders are replaced by the launched game's HWND and a new trace path. Example Mirage args for a compatible revision: ["--hwnd","{hwnd}","--present-trace","{trace}","--stop-event","{stop_event}","--source","0","--fg","1","--multiplier","2","--fermi-native"]. Confirm adapter enumeration independently; indices are examples only. Sidecar must remain running until capture completes, then honor the named stop event and exit normally. Without this, display evidence is unverified.

Approval SHA-256 is over exact config bytes + one NUL byte + replay plan bytes. Generate it locally after review:

    python -c "import hashlib,pathlib; print(hashlib.sha256(pathlib.Path('sidecar.json').read_bytes()+bytes(1)+pathlib.Path('replay.json').read_bytes()).hexdigest())"

Run the approved pass:

    python tools/catalyst_v1.py sidecar sidecar.json replay.json new-capture-dir --approve-sha256 HASH --report new-capture.json

F12 aborts foreground replay. Physical comparison requires Windows kill-on-close job assignment for its game, sidecar and capture processes; denial aborts the pass. Assignment is after launch and is not a security sandbox. This prototype does not run unattended, upload evidence, select GPUs by verified workload identity or automatically approve candidates. Keep raw ETW and logs local; they may contain process names. Verify exact hardware identity, correctness, workload repeatability and independent confirmation before using physical gates. ETW is not optical proof. The v1.0 scope ledger lists remaining required work.

## Repeated comparisons and pinned builds

`physical-compare` accepts baseline and candidate sidecar configurations with identical common settings, distinct executable hashes, captures and confirmation_captures (5–20 each), exact Windows devices, native_reference, and metric policy. Required metrics: displayed_fps, generated_displayed_fps, dropped_fraction, display_p95_ms; optional game_displayed_fps. Each policy entry must specify direction, absolute, max_regression_percent and max_relative_mad. A minimum generation rate above zero is mandatory. Failed or unstable data does not advance to confirmation.

`build-compare` accepts an absolute local repo, full baseline and candidate commit hashes, reviewed build/test argv arrays, a repository-relative .exe artifact, timeout_seconds, common sidecar replay fields (excluding executable and hash), and comparison settings (excluding baseline/candidate). It builds both revisions in detached worktrees in a new clone, hashes the built executables, then runs the same physical comparison. The original checkout is untouched by the orchestrator. This is not a security sandbox; build/test commands are trusted code. Output trees and raw evidence are retained for review. Neither mode publishes or promotes code. Both use the exact config + NUL + replay approval hash described above.

The result `review_required` means both display-metric phases passed. It does not certify adapter execution, scene repeatability, interpolation correctness, or release readiness. The hardware and visual gates still need independent qualification.

A deliberately incomplete example is `examples/physical-sidecar-build.template.json`. Replace every placeholder, confirm both adapter indices using the selected executable's enumeration and calibrate the policy using a repeatable workload before approving. Example FPS thresholds are illustrative, not measured qualification results. Baseline and candidate must support the same argv; unsupported options are a blocked comparison, not grounds to silently change settings.
