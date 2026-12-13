"""Two independent marked CPU sites for a reproducible composition demo."""
import sys

def first(n):
    # catalyst:range-sum
    return sum(range(n))

def second(n):
    # catalyst:range-sum
    return sum(range(n))

if __name__=="__main__":
    if "--check" in sys.argv:
        for n in (-5,0,1,10,10000):
            assert first(n)==second(n)==sum(range(n))
    else:
        assert first(10_000_000)+second(10_000_000)==99_999_990_000_000
