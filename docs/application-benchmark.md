# v0.8.7 — application benchmarking

Studio > Benchmarks accepts a trusted executable and optional second executable, each with its own JSON argv array. Select finite, equivalent workloads that exit on completion. No Git or compiler is required. CLI:

    python catalyst.py --app-benchmark app.json --report result.json

Example configuration (replace paths and arguments):

    {"baseline":{"argv":["C:/apps/v1/bench.exe","--iterations","100"]},"candidate":{"argv":["C:/apps/v2/bench.exe","--iterations","100"]},"samples":9,"warmups":2,"timeout_seconds":120,"telemetry":true}

Timing alternates order, reports raw wall samples, median, relative MAD, paired wins and executable SHA-256. Optional process telemetry is a separate pass. Results are descriptive; equal work and correctness are not verified. Interactive apps need a deterministic finite benchmark mode; arbitrary GUI automation, automatic termination after a fixed window, complete dependency hashing and sandboxing are not provided. Studio retains each config/report in its app-local benchmarks folder. Physical Windows verification remains required.
