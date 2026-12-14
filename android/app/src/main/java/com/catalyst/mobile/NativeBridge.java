package com.catalyst.mobile;
final class NativeBridge {
    static { System.loadLibrary("catalyst_mobile"); }
    static native String gpuInfo();
    static native String cpu();
    static native String trial(byte[] baseline, byte[] candidate, int samples);
    private NativeBridge() {}
}
