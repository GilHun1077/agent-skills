def sum_inclusive(n: int) -> int:
    """Return 1 + 2 + ... + n."""
    total = 0
    for i in range(1, n):  # BUG: off-by-one, should be range(1, n + 1)
        total += i
    return total


if __name__ == "__main__":
    assert sum_inclusive(5) == 15, f"expected 15, got {sum_inclusive(5)}"
    print("OK")
