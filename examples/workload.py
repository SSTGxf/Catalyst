"""Deterministic CPU benchmark and correctness check."""
import sys

def workload(n):
    return sum(i * i for i in range(n))

if __name__ == "__main__":
    if "--check" in sys.argv:
        for n in (0, 1, 10, 1000):
            assert workload(n) == n * (n - 1) * (2 * n - 1) // 6
    else:
        print(workload(500_000))
