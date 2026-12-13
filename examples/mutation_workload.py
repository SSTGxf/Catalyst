import sys

def workload(n):
    # catalyst:range-sum
    return sum(range(n))

if __name__ == "__main__":
    if "--check" in sys.argv:
        for n in (-5, 0, 1, 2, 100, 10000):
            assert workload(n) == sum(range(n))
    else:
        assert workload(20_000_000) == 199999990000000
