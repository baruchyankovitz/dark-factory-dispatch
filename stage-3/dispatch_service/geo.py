"""Map arithmetic (spec section 3, with traffic): a traffic table is a tuple of
(from, seconds_per_block) rows, rising by `from`, the first at 0."""
import bisect

DEFAULT_TRAFFIC = ((0, 20),)


def rate(traffic, t):
    i = bisect.bisect_right(traffic, (t, 1 << 60)) - 1
    return traffic[max(i, 0)][1]


def blocks(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def travel_seconds(a, b, t, traffic):
    """Seconds from a to b for a courier leaving a at t: the whole trip at the rate then."""
    return rate(traffic, t) * blocks(a, b)
