"""Numbers rounded as the page rounds them (fx in index.html): one exactly halfway goes away from zero, whatever its last
binary digit is. Python's own round() and :.1f send it to the even digit, so 285 points in 20 games would read 14.3 on one page
and 14.2 on another."""
import math
from decimal import Decimal, ROUND_HALF_UP


def rnd(x, d=1):
    """x to d decimals, as a number"""
    x = float(x)
    return float(Decimal(x + math.copysign(1e-9, x)).quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_UP))


def mins(m):
    """a box score's minutes (stored to 4 decimals) back to whole seconds, so that a sum of games rounds right"""
    return round((m or 0) * 60) / 60


def fixed(x, d=1):
    """x to d decimals, as text"""
    return f"{rnd(x, d):.{d}f}"
