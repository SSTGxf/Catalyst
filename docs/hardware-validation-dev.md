# Local physical validation development workflow

Do not run on a shared desktop, important save, online multiplayer or elevated application. Use a trusted offline test copy and actual game EXE. This branch is not release qualified.

The development CLI separates capture, analysis and acceptance. `python tools/catalyst_v1.py --help` lists commands. First record a reviewed replay with existing CAR (see runtime.md). Sidecar replay requires a local config with game/game_args/game_sha256, sidecar/sidecar_args/sidecar_sha256, presentmon/presentmon_sha256, and integer sidecar_warmup. All paths must refer to trusted local EXEs. Use the sidecar's documented CLI; whole-token {hwnd}, {trace} and {stop_event} placeholders are replaced by the launched game's HWND and a new trace path. Example Mirage args for a compatible revision: ["--hwnd","{hwnd}","--present-trace","{trace}","--stop-event","{stop_event}","--source","0","--fg","1","--multiplier","2","--fermi-native"]. Confirm adapter enumeration independently; indices are examples only. Sidecar must remain running until capture completes, then honor the named stop event and exit normally. Without this, display evidence is unverified.

Approval SHA-256 is over exact config bytes + one NUL byte + replay plan bytes. Generate it locally after review:

    python -c "import hashlib,pathlib; print(hashlib.sha256(pathlib.Path('sidecar.json').read_bytes()+bytes(1)+pathlib.Path('replay.json').read_bytes()).hexdigest())"

Run the approved pass:

    python tools/catalyst_v1.py sidecar sidecar.json replay.json new-capture-dir --approve-sha256 HASH --report new-capture.json

F12 aborts foreground replay. Root processes are stopped; child process containment is not implemented. This prototype does not run unattended, upload evidence, select GPUs by verified workload identity or automatically approve candidates. Keep raw ETW and logs local; they may contain process names. Verify exact hardware identity, correctness, workload repeatability and independent confirmation before using physical gates. ETW is not optical proof. The v1.0 scope ledger lists remaining required work.
