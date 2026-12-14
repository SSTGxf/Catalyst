import sys

def workload(n):
    # catalyst:range-sum
    return sum(range(n))

if __name__ == "__main__":
    if "--check" in sys.argv:
        for n in (-5, 0, 1, 2, 100, 10000):
            assert workload(n) == sum(range(n))
    elif "--batch" in sys.argv:
        # Repeated varying inputs keep both paths doing meaningful work.
        total=0
        for i in range(4_194_304):
            total += workload(i & 63)
        assert total == 41_664 * 65_536
    else:
        assert workload(20_000_000) == 199999990000000
