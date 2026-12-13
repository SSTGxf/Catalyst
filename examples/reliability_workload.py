"""Portable fixture for RSS and repeated-output validation."""
import sys
import time

if __name__ == "__main__":
    if sys.argv[1] == "memory":
        data = bytearray(4 * 1024 * 1024)
        for i in range(0,len(data),4096):
            data[i] = 1
        time.sleep(.6)
        print(len(data))
    else:
        print("deterministic result")
