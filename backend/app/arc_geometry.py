"""One-time exact arc authoring and persistent circle/witness validation."""
import math
from fractions import Fraction

_BUDGET = Fraction(1, 1_000_000_000)


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _points_finite(points):
    return all(isinstance(point, (list, tuple)) and len(point) == 2 and all(_finite(value) for value in point)
               for point in points)


def _support_valid(support):
    return (isinstance(support, dict) and _points_finite([support.get("center_mm")])
            and _finite(support.get("radius_mm")) and support["radius_mm"] > 0)


def _distance_squared(a, b):
    return sum((a[axis] - b[axis]) ** 2 for axis in (0, 1))


def arc_parameters(start, through, end, support):
    """Read the current circle; never reconstruct it from the witnesses."""
    if not _points_finite([start, through, end]) or not _support_valid(support):
        return None
    center = support["center_mm"]
    angles = [math.atan2(point[1] - center[1], point[0] - center[0]) for point in (start, through, end)]
    last, middle = (angles[2] - angles[0]) % math.tau, (angles[1] - angles[0]) % math.tau
    if not math.isfinite(last) or not math.isfinite(middle) or last == 0 or middle in (0, last):
        return None
    return {"center": center, "radius": support["radius_mm"], "start": angles[0],
            "sweep": last if middle <= last else last - math.tau}


def validate_arc_support(start, through, end, support):
    points = [start, through, end]
    if (not _points_finite(points) or not _support_valid(support)
            or any(abs(value) > 10000 for point in points for value in point)):
        return False
    a, b, c = [tuple(Fraction(value) for value in point) for point in points]
    area = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    if len({a, b, c}) != 3 or abs(area) <= _BUDGET:
        return False
    center = tuple(Fraction(value) for value in support["center_mm"])
    radius = Fraction(support["radius_mm"])
    lower, upper = max(0, radius - _BUDGET) ** 2, (radius + _BUDGET) ** 2
    return (all(lower <= _distance_squared(point, center) <= upper for point in (a, b, c))
            and arc_parameters(start, through, end, support) is not None)


def _nearest_even(value):
    lower, remainder = divmod(value.numerator, value.denominator)
    return lower + (2 * remainder > value.denominator
                    or 2 * remainder == value.denominator and lower % 2 != 0)


def _sqrt_nearest_even(value):
    lower = math.isqrt(value.numerator // value.denominator)
    comparison = 4 * value.numerator - value.denominator * (2 * lower + 1) ** 2
    return lower + (comparison > 0 or comparison == 0 and lower % 2 != 0)


def create_arc_support(start, through, end):
    points = [start, through, end]
    if (not _points_finite(points) or any(abs(value) > 10000 for point in points for value in point)):
        raise ValueError("圆弧作者点须有限且位于 ±10000 mm 内")
    a, b, c = [tuple(Fraction(value) for value in point) for point in points]
    bx, by, cx, cy = b[0] - a[0], b[1] - a[1], c[0] - a[0], c[1] - a[1]
    area = bx * cy - by * cx
    if len({a, b, c}) != 3 or abs(area) <= _BUDGET:
        raise ValueError("圆弧需要三个不同且不共线的点")
    b2, c2, denominator = bx * bx + by * by, cx * cx + cy * cy, 2 * area
    center = (a[0] + (cy * b2 - by * c2) / denominator,
              a[1] + (bx * c2 - cx * b2) / denominator)
    radius_squared = _distance_squared(a, center)
    longest = max(Fraction(1), _distance_squared(a, b), _distance_squared(b, c), _distance_squared(c, a))
    exponent = 0
    while Fraction(2 ** (2 * exponent)) < longest:
        exponent += 1
    quantum = Fraction(2) ** (exponent - 50)
    values = [float(_nearest_even(value / quantum) * quantum) for value in center]
    radius_value = float(_sqrt_nearest_even(radius_squared / quantum ** 2) * quantum)
    support = {"center_mm": values, "radius_mm": radius_value}
    if not _support_valid(support):
        raise ValueError("圆弧创建数值无效")
    actual_center, radius = tuple(Fraction(value) for value in values), Fraction(radius_value)
    displacement = _distance_squared(actual_center, center)
    # These exact coefficient gates bound the complete finite arc by 4*centerShift + radiusShift <= 1e-9 mm.
    if (displacement > (_BUDGET / 8) ** 2 or radius <= _BUDGET / 2
            or not (radius - _BUDGET / 2) ** 2 <= radius_squared <= (radius + _BUDGET / 2) ** 2
            or displacement > radius_squared / 4
            or not (2 * radius / 3) ** 2 <= radius_squared <= (2 * radius) ** 2):
        raise ValueError("圆弧创建精度不足")
    geometry = arc_parameters(start, through, end, support)
    if geometry is None or not 1e-9 < abs(geometry["sweep"]) < math.tau - 1e-9:
        raise ValueError("圆弧创建角区间退化")
    return support
