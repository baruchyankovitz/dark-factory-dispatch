"""Map arithmetic (spec section 3)."""


def travel_seconds(a, b):
    return 20 * (abs(a[0] - b[0]) + abs(a[1] - b[1]))


def blocks(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1])
