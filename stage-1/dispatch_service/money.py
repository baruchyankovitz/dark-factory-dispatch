"""Price split and order value (spec section 9). Pure integer arithmetic."""
from .geo import blocks


def split(price, restaurant_loc, dropoff):
    restaurant = price * 70 // 100
    courier = min(600 + 10 * blocks(restaurant_loc, dropoff), price - restaurant)
    return restaurant, courier, price - restaurant - courier


def delivered_value(price, promised_by, delivered_at):
    late = delivered_at - promised_by
    if late <= 0:
        return price
    if late <= 1800:
        return price * (1800 - late) // 1800
    return -(price // 2)


def undelivered_value(price, promised_by, latest_at):
    return -(price // 2) if latest_at > promised_by + 1800 else 0
