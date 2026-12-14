# Catalyst Mobile v0.1.0-alpha

Native Android ARM64 laboratory for Catalyst. Java native Android Views, C++17 JNI, Vulkan compute; no Windows emulation, root, network permission or on-device Python dependency.

## Tester
1. Download the ARM64 debug-signed APK from the Android prerelease or the Android APK workflow artifact (verify SHA256).
2. Install from a trusted source on an ARM64 Android 8+ phone. Launch Catalyst Mobile; inspect SoC, RAM, ABI and Vulkan identity. If Vulkan timestamps are unavailable, GPU experiments fail rather than use CPU submit times.
3. Run the native CPU benchmark. Export JSON.
4. Optionally import a folder or ZIP. The read-only source catalog recognizes a unique byte-identical BioCompute gemm_tuned.comp. No imported executable or script runs; no files are extracted from ZIP or modified. Other sources are inventory only.
5. Run Vulkan optimization in the foreground with the phone cool. Six single-stride shared-memory variants are tested against the identical fixed tile32 FP32 baseline. Each independent phase tests three edge shapes and validates every timed output against CPU reference. Timing uses GPU queries, paired alternating order, 5 samples, one 9-sample retry only if noisy and promising, and an independent confirmation. No approval if device identity differs, baseline drift exceeds 10%, or correctness fails. Gates: 5% gain, 5% relative MAD, 80% wins.
6. Export JSON evidence. A unified shader patch is available only if the entire search completes, a candidate independently passes, and the imported shader matched the exact bundled source. Review and run full host-project integration tests before applying any patch.

The app reports Android thermal status, not inferred temperatures, utilization, power or NPU counters. Severe thermal status stops the search between native trials; the native driver may still need time to complete in-flight work. A GPU timestamp query interval is not a full-engine or training benchmark.

## Build
Android SDK 35, NDK 27.0.12077973, CMake 3.22.1, JDK 17, Gradle 8.9. From android/: gradle :app:assembleDebug :app:testDebugUnitTest. AGP compiles the bundled GLSL variants to SPIR-V at build time. GitHub Actions verifies APK contents and publishes debug-signed alpha releases. Signing identity of debug builds may differ between CI runs; uninstall an old debug APK if Android rejects an upgrade, after exporting results. No release signing or store distribution is configured.

## Scope
This is a first alpha implementing a narrow portable optimization loop, not the complete Windows Catalyst engine. Generic project building, arbitrary GLSL compilation, Python engine sharing, native Android profiling counters, FP16, arbitrary Android app optimization, background execution, and stable signing remain out of scope. Source inventory does not establish arbitrary project compatibility. The BioCompute source provenance is documented separately. Physical Adreno validation is required before claiming speed gains or readiness.

CI uses Google's documented Maven Central mirror ahead of the default central repository to mitigate HTTP 429 responses from Maven Central. Local builds retain the standard repositories unless CATALYST_MAVEN_MIRROR=google is set. Dependency versions are unchanged.
