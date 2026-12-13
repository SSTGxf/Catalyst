"""Deliberately expensive deterministic function for profiler validation."""
def hot_loop():
    total = 0
    for i in range(3_000_000):
        total += i * i
    return total

if __name__ == "__main__":
    result = hot_loop()
    assert result == 3_000_000 * 2_999_999 * 5_999_999 // 6
    print(result)
