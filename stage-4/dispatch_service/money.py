"""Price split and order value (spec section 9). Pure integer arithmetic."""

def split(price, pay, two=False):
    """`pay` is the order's share of the legs it travelled (section 9, shared travel).
    Returns (restaurant, second_restaurant, courier, platform); the second is 0 unless `two`."""
    restaurants = price * 70 // 100
    second = restaurants // 2 if two else 0
    courier = min(600 + pay, price - restaurants)
    return restaurants - second, second, courier, price - restaurants - courier


def delivered_value(price, promised_by, delivered_at):
    late = delivered_at - promised_by
    if late <= 0:
        return price
    if late <= 1800:
        return price * (1800 - late) // 1800
    return -(price // 2)


def undelivered_value(price, promised_by, latest_at):
    return -(price // 2) if latest_at > promised_by + 1800 else 0
