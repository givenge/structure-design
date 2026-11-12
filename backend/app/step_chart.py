"""Finite smooth STEP charts; exact Bernstein bounds and fixed OCCT 7.9.3 D0 bounds."""

from dataclasses import dataclass
from fractions import Fraction as Q
import ctypes
import math
import struct
import sys


_BUDGET = Q(1, 10**9)
_UNIT_ROUNDOFF = Q(1, 2**53)
_TINY = Q(1, 2**1022)
_QUANTUM = Q(1, 2**160)


def _rounding_mode():
    try:
        function = ctypes.CDLL(None).fegetround
        function.argtypes, function.restype = [], ctypes.c_int
        return function()
    except (AttributeError, OSError) as error:
        raise ValueError("STEP chart cannot verify the current binary64 rounding mode") from error


def _q(value):
    if isinstance(value, Q):
        return value
    if not math.isfinite(value):
        raise ValueError("STEP chart has a non-finite basis value")
    return Q(value)


def _add(a, b):
    return [(a[i] if i < len(a) else Q(0)) + (b[i] if i < len(b) else Q(0))
            for i in range(max(len(a), len(b)))]


def _scale(a, value):
    return [item * value for item in a]


def _multiply(a, b):
    result = [Q(0)] * (len(a) + len(b) - 1)
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            result[i + j] += x * y
    return result


def _compose(outer, inner):
    result = [Q(0)]
    for coefficient in reversed(outer):
        result = _add(_multiply(result, inner), [coefficient])
    while len(result) > 1 and result[-1] == 0:
        result.pop()
    return result


def _polynomial(poles):
    degree = len(poles) - 1
    result = [Q(0)] * (degree + 1)
    for i, pole in enumerate(poles):
        for j in range(degree - i + 1):
            result[i + j] += pole * math.comb(degree, i) * math.comb(degree - i, j) * (-1)**j
    return result


def _coefficients(power, degree):
    if degree < len(power) - 1:
        raise ValueError("STEP chart polynomial exceeds its declared degree")
    return [sum((power[k] if k < len(power) else Q(0)) * Q(math.comb(i, k), math.comb(degree, k))
                for k in range(i + 1)) for i in range(degree + 1)]


def _bound(before, after):
    differences = [_add(a, _scale(b, -1)) for a, b in zip(before, after)]
    degree = max(len(axis) - 1 for axis in differences)
    coefficients = [_coefficients(axis, degree) for axis in differences]
    return max(sum(abs(axis[i]) for axis in coefficients) for i in range(degree + 1))


def _increasing(poles):
    return poles[0] == 0 and poles[-1] == 1 and all(b > a for a, b in zip(poles, poles[1:]))


def _rounded(value):
    """Check binary64 nearest-even and exclude nonnormal cache intermediates."""
    try:
        floating = float(value)
    except OverflowError as error:
        raise ValueError("STEP chart cache overflows binary64") from error
    if not math.isfinite(floating) or (value and abs(floating) < sys.float_info.min):
        raise ValueError("STEP chart cache has a nonnormal binary64 intermediate")
    result = Q(floating)
    neighbors = [math.nextafter(floating, direction) for direction in (-math.inf, math.inf)]
    if not all(math.isfinite(item) for item in neighbors):
        raise ValueError("STEP chart cache approaches binary64 overflow")
    lower, upper = [(result + Q(item)) / 2 for item in neighbors]
    if not lower <= value <= upper or (value in (lower, upper)
            and struct.unpack(">Q", struct.pack(">d", floating))[0] % 2):
        raise ValueError("STEP chart requires binary64 nearest-even rounding")
    return result


def _step_value(value, real_format=None):
    value = _q(value)
    floating = float(value)
    if real_format is None:
        precision = ".12f" if .1 <= abs(floating) < 1000 else ".12E"
    elif real_format == "bounded-17":
        precision = ".16E" if 1e-99 <= abs(floating) < 1e99 else ".15E"
    else:
        raise ValueError("unsupported STEP real format")
    text = format(floating, precision)
    parsed = _q(float(text))
    # Match OCCT's default or the explicit format bounded by Send(real)'s 24-byte buffer.
    error = abs(parsed - value) + _q(math.ulp(float(parsed)))
    if value == parsed and value.denominator == 1:
        error = Q(0)
    return parsed, error


def _step_poles(poles, real_format=None):
    values = [[_step_value(value, real_format) for value in pole] for pole in poles]
    return [[value for value, _ in pole] for pole in values], max(sum(error for _, error in pole) for pole in values)


@dataclass(frozen=True)
class _Ball:
    lo: Q
    hi: Q
    error: Q = Q(0)

    @classmethod
    def constant(cls, value):
        return cls(_q(value), _q(value))

    @classmethod
    def interval(cls, low, high, error=0):
        low, high, error = map(_q, (low, high, error))
        if low > high or error < 0:
            raise ValueError("STEP chart evaluator interval is invalid")
        return cls(low, high, error)

    @property
    def magnitude(self):
        return max(abs(self.lo), abs(self.hi))

    def _operation(self, low, high, propagated):
        magnitude = max(abs(low), abs(high))
        exact_error = propagated + _UNIT_ROUNDOFF * (magnitude + propagated) + _TINY
        units = exact_error / _QUANTUM
        error = Q(-(-units.numerator // units.denominator)) * _QUANTUM
        if magnitude + error > Q(sys.float_info.max):
            raise ValueError("STEP chart evaluator can overflow binary64")
        return _Ball(low, high, error)

    def __add__(self, other):
        other = _ball(other)
        return self._operation(self.lo + other.lo, self.hi + other.hi, self.error + other.error)

    def __sub__(self, other):
        other = _ball(other)
        return self._operation(self.lo - other.hi, self.hi - other.lo, self.error + other.error)

    def __mul__(self, other):
        other = _ball(other)
        values = [a * b for a in (self.lo, self.hi) for b in (other.lo, other.hi)]
        propagated = self.magnitude * other.error + other.magnitude * self.error + self.error * other.error
        return self._operation(min(values), max(values), propagated)

    def __truediv__(self, other):
        other = _ball(other)
        minimum = min(abs(other.lo), abs(other.hi))
        if other.lo <= 0 <= other.hi or minimum <= other.error:
            raise ValueError("STEP chart evaluator denominator can reach zero")
        values = [a / b for a in (self.lo, self.hi) for b in (other.lo, other.hi)]
        propagated = (self.error + max(map(abs, values)) * other.error) / (minimum - other.error)
        return self._operation(min(values), max(values), propagated)


def _ball(value):
    return value if isinstance(value, _Ball) else _Ball.constant(value)


def _eval(poles, a, b, parameter):
    values = list(poles)
    x = (b - parameter) / (b - a)
    y = _ball(1) - x
    for level in range(len(values) - 1):
        for index in range(len(values) - level - 1):
            values[index] = values[index] * x + y * values[index + 1]
    return values[0]


def _horner(coefficients, parameter):
    value = coefficients[-1]
    for coefficient in reversed(coefficients[:-1]):
        value = value * parameter + coefficient
    return value


def _curve_error(poles):
    """Both fixed single-span BSplCLib Eval and start-based Bohm/Horner paths."""
    if len(poles) == 12:
        derivatives = _bohm_constants(poles, Q(0))
        factor, actual = Q(1), []
        for order, value in enumerate(derivatives):
            actual.append(_rounded(value * factor))
            factor = _rounded(factor * _rounded(Q(1, order + 1)))
        coefficient_error = _bound([_polynomial(list(map(_q, poles)))], [actual])
        cached = _horner(list(map(_ball, actual)), _Ball.interval(0, 1))
        direct_errors = [_eval(list(map(_ball, poles)), _ball(0), _ball(1),
                               _Ball.interval(Q(i, 16), Q(i + 1, 16))).error for i in range(16)]
        return max(cached.error + coefficient_error, *direct_errors)
    values = list(map(_ball, poles))
    direct = _eval(values, _ball(0), _ball(1), _Ball.interval(0, 1))
    degree = len(values) - 1
    for level in range(degree):
        for index in range(degree - 1, level - 1, -1):
            values[index + 1] = (values[index + 1] - values[index]) * (_ball(1) / (_ball(1) - 0))
    for level in range(degree):
        for index in range(level, -1, -1):
            values[index] = values[index] + (_ball(0) - 0) * values[index + 1]
    factor = _ball(degree)
    for order in range(1, degree + 1):
        values[order] = values[order] * factor
        factor = factor * (degree - order)
    factor, coefficients = _ball(1), []
    for order, value in enumerate(values):
        coefficients.append(value * factor)
        factor = factor * ((_ball(1) - 0) / (order + 1))
    cached = _horner(coefficients, (_Ball.interval(0, 1) - 0) / (_ball(1) - 0))
    return max(direct.error, cached.error)


def finite_station_trim(curve, first, last, *, real_format):
    """Bound an expanded degree-one STEP basis with its original literal trim."""
    from OCP.BSplCLib import BSplCLib
    from OCP.TColgp import TColgp_Array1OfPnt
    from OCP.TColStd import TColStd_Array1OfReal, TColStd_Array2OfReal
    from OCP.gp import gp_Pnt

    if (_rounding_mode() != 0 or real_format != "bounded-17"
            or curve.DynamicType().Name() != "Geom_BSplineCurve" or curve.Degree() != 1
            or curve.IsPeriodic() or curve.IsRational() or curve.NbPoles() != 2 or curve.NbKnots() != 2
            or [curve.Multiplicity(i) for i in (1, 2)] != [2, 2]
            or [curve.Weight(i) for i in (1, 2)] != [1., 1.]):
        raise ValueError("STEP station trim requires a finite degree-one bounded-17 basis")
    f, l = map(_q, (first, last))
    if l <= f or [curve.Knot(i) for i in (1, 2)] != [first, last]:
        raise ValueError("STEP station trim must preserve the original clamped literal interval")
    poles = [list(map(_q, curve.Pole(i).Coord())) for i in (1, 2)]
    margin = (l - f) * Q(1, 2**40)
    knots = [_rounded(f - margin), _rounded(l + margin)]
    encoded = [_step_value(value, real_format) for value in knots]
    parsed_knots = [value for value, _ in encoded]
    if not parsed_knots[0] < f < l < parsed_knots[1]:
        raise ValueError("STEP station trim expansion is lost in serialization")
    encoded_poles = [[_step_value(value, real_format) for value in point] for point in poles]
    parsed_poles = [[value for value, _ in point] for point in encoded_poles]

    def array(values):
        result = TColStd_Array1OfReal(1, len(values))
        for index, value in enumerate(values, 1):
            result.SetValue(index, float(value))
        return result

    def evaluator(points, limits):
        net = TColgp_Array1OfPnt(1, 2)
        for index, point in enumerate(points, 1):
            net.SetValue(index, gp_Pnt(*map(float, point)))
        a, b = limits
        span = _rounded(b - a)
        if span != b - a or not 0 <= (f - a) / span <= (l - a) / span <= 1:
            raise ValueError("STEP station trim cache requires an exact span containing its literal interval")
        cache = TColStd_Array2OfReal(1, 2, 1, 4)
        BSplCLib.BuildCache_s(float(a), float(span), False, 1, 2,
                             array([a, a, b, b]), net, array([1., 1.]), cache)
        domain = _Ball.interval(f, l)
        normalized = (domain - a) / span
        errors = []
        for axis in range(3):
            power = _polynomial([point[axis] for point in points])
            ideal = _compose(power, [0, span / (b - a)])
            actual = [_q(cache.Value(index, axis + 1)) for index in (1, 2)]
            bias = _bound([ideal], [actual])
            cached = _horner(list(map(_ball, actual)), normalized).error + bias
            direct = _eval([_ball(point[axis]) for point in points], _ball(a), _ball(b), domain).error
            errors.append(max(cached, direct))
        return sum(errors)

    before = [_polynomial([point[axis] for point in poles]) for axis in range(3)]
    mapping = [(f - parsed_knots[0]) / (parsed_knots[1] - parsed_knots[0]),
               (l - f) / (parsed_knots[1] - parsed_knots[0])]
    after = [_compose(_polynomial([point[axis] for point in parsed_poles]), mapping) for axis in range(3)]
    stored = _bound(before, after)
    native_error, parsed_error = evaluator(poles, [f, l]), evaluator(parsed_poles, parsed_knots)
    uncertain_knots = [_Ball.interval(value, value, error) for value, error in encoded]
    serialization = sum(_eval([_Ball.interval(point[axis][0], point[axis][0], point[axis][1])
                               for point in encoded_poles], *uncertain_knots, _Ball.interval(f, l)).error
                        for axis in range(3))
    bound = stored + native_error + parsed_error + serialization
    if bound > _BUDGET:
        raise ValueError("STEP station trim complete support exceeds the 1e-9 mm budget")
    return {"poles": [list(map(float, point)) for point in poles], "knots": list(map(float, knots)),
            "interval": [first, last], "bounds": {key: math.nextafter(float(value), math.inf)
                for key, value in {"stored": stored, "native_evaluator": native_error,
                                   "parsed_evaluator": parsed_error, "serialization": serialization,
                                   "complete": bound}.items()}}


def _bohm_constants(poles, center=Q(1, 2)):
    values = list(map(_q, poles))
    degree = len(values) - 1
    for level in range(degree):
        for index in range(degree - 1, level - 1, -1):
            values[index + 1] = _rounded(_rounded(values[index + 1] - values[index]) * 1)
    for level in range(degree):
        for index in range(level, -1, -1):
            product = center * values[index + 1]
            if _rounded(product) != product:
                raise ValueError("STEP chart cache multiply/add is not proven FMA-equivalent")
            values[index] = _rounded(values[index] + product)
    factor = Q(degree)
    for order in range(1, degree + 1):
        values[order] = _rounded(values[order] * factor)
        factor = _rounded(factor * (degree - order))
    return values


def _surface_cache(poles):
    degree = len(poles[0]) - 1
    cache = []
    for axis in range(3):
        u_derivatives = [_bohm_constants([poles[0][j][axis], poles[1][j][axis]]) for j in range(degree + 1)]
        derivatives = [_bohm_constants([u_derivatives[j][i] for j in range(degree + 1)]) for i in range(2)]
        coefficients = [[Q(0)] * (degree + 1) for _ in range(2)]
        factor_v = Q(1)
        for row in range(degree + 1):
            factor_u = Q(1)
            for column in range(2):
                coefficients[column][row] = _rounded(derivatives[column][row] * _rounded(factor_u * factor_v))
                factor_u = _rounded(factor_u * _rounded(Q(1, 2) / (column + 1)))
            factor_v = _rounded(factor_v * _rounded(Q(1, 2) / (row + 1)))
        cache.append(coefficients)
    return cache


def _world_error(values):
    # Include identity Location arithmetic even when the adaptor skips it.
    return sum((values[0] * int(axis == 0) + values[1] * int(axis == 1)
                + values[2] * int(axis == 2) + 0).error for axis in range(3))


def _surface_error(poles, u_knots, ranges, errors):
    ua, ub = u_knots
    if ub - ua != 1 or _rounded(ua + Q(1, 2)) != ua + Q(1, 2):
        raise ValueError("STEP chart evaluator requires an exact unit U span and midpoint")
    actual = _surface_cache(poles)
    ideal = []
    for axis in range(3):
        lower, upper = [_polynomial([pole[axis] for pole in row]) for row in poles]
        center = _scale(_add(lower, upper), Q(1, 2))
        slope = _scale(_add(upper, _scale(lower, -1)), Q(1, 2))
        ideal.append([_compose(value, [Q(1, 2), Q(1, 2)]) for value in (center, slope)])
    normalized = [[(value - ua - Q(1, 2)) * 2 for value in ranges[0]],
                  [(value - Q(1, 2)) * 2 for value in ranges[1]]]
    low, high = normalized[1]
    coefficient_error = max(_bound(
        [_compose(_add(axis[0], _scale(axis[1], u)), [low, high - low]) for axis in actual],
        [_compose(_add(axis[0], _scale(axis[1], u)), [low, high - low]) for axis in ideal]) for u in normalized[0])
    u = _Ball.interval(*ranges[0], errors[0])
    v = _Ball.interval(*ranges[1], errors[1])
    nu, nv = (u - (ua + Q(1, 2))) / Q(1, 2), (v - Q(1, 2)) / Q(1, 2)
    cached = [_horner([_horner(list(map(_ball, row)), nv) for row in axis], nu) for axis in actual]
    cached_error = _world_error(cached) + coefficient_error
    direct_errors = []
    low, high = ranges[1]
    # Closed intervals cover the full domain; these are not sampled parameters.
    for segment in range(16):
        v = _Ball.interval(low + (high - low) * Q(segment, 16),
                           low + (high - low) * Q(segment + 1, 16), errors[1])
        values = []
        for axis in range(3):
            along_u = [_eval([_ball(poles[0][j][axis]), _ball(poles[1][j][axis])], _ball(ua), _ball(ub), u)
                       for j in range(len(poles[0]))]
            values.append(_eval(along_u, _ball(0), _ball(1), v) / 1)
        direct_errors.append(_world_error(values))
    return max(cached_error, *direct_errors)


def _surface_polynomial(poles, u_knots, uv):
    u = _scale(_add(uv[0], [-u_knots[0]]), 1 / (u_knots[1] - u_knots[0]))
    result = []
    for axis in range(3):
        lower, upper = [_compose(_polynomial([pole[axis] for pole in row]), uv[1]) for row in poles]
        result.append(_add(lower, _multiply(u, _add(upper, _scale(lower, -1)))))
    return result


def smooth_chart(surface, target_pcurve, first, last, boundary_u, *, real_format=None):
    """Build a chart from actual local spline objects without mutating them.

    The caller verifies identity Face Location, all edge uses and literal trims.
    The old opposite PCurve must be the exact (opposite U, t) line; both stations
    must remain at V=0/1. Bounds include those line and the returned spline D0
    paths with the writer's declared serialization format. Final reader
    obligations belong to the writer.
    """
    if _rounding_mode() != 0:
        raise ValueError("STEP chart requires the current binary64 nearest rounding mode")
    if (surface.DynamicType().Name() != "Geom_BSplineSurface"
            or (surface.UDegree(), surface.VDegree()) != (1, 2)
            or surface.IsUPeriodic() or surface.IsVPeriodic() or surface.IsURational() or surface.IsVRational()
            or (surface.NbUPoles(), surface.NbVPoles(), surface.NbUKnots(), surface.NbVKnots()) != (2, 3, 2, 2)
            or [surface.UMultiplicity(i) for i in (1, 2)] != [2, 2]
            or [surface.VMultiplicity(i) for i in (1, 2)] != [3, 3]
            or any(surface.Weight(i, j) != 1 for i in (1, 2) for j in (1, 2, 3))):
        raise ValueError("STEP chart requires a clamped nonrational single-span degree [1,2] surface")
    if target_pcurve.DynamicType().Name() != "Geom2d_BSplineCurve":
        raise ValueError("STEP chart requires a degree 4, 6 or 11 target PCurve")
    degree = target_pcurve.Degree()
    if (degree not in (4, 6, 11) or target_pcurve.IsPeriodic() or target_pcurve.IsRational()
            or target_pcurve.NbPoles() != degree + 1 or target_pcurve.NbKnots() != 2
            or [target_pcurve.Multiplicity(i) for i in (1, 2)] != [degree + 1] * 2
            or any(target_pcurve.Weight(i) != 1 for i in range(1, degree + 2))):
        raise ValueError("STEP chart requires a clamped nonrational single-span degree 4, 6 or 11 PCurve")
    u_knots = [_q(surface.UKnot(i)) for i in (1, 2)]
    v_knots = [_q(surface.VKnot(i)) for i in (1, 2)]
    if u_knots[1] - u_knots[0] != 1 or _rounded(u_knots[0] + Q(1, 2)) != u_knots[0] + Q(1, 2):
        raise ValueError("STEP chart evaluator requires an exact unit U span and midpoint")
    if v_knots != [0, 1] or [_q(first), _q(last)] != v_knots or [target_pcurve.Knot(i) for i in (1, 2)] != v_knots:
        raise ValueError("STEP chart evaluator requires the checked V and literal trim [0,1]")
    boundary_u = _q(boundary_u)
    if boundary_u not in u_knots:
        raise ValueError("STEP chart target is not a U boundary")
    boundary = u_knots.index(boundary_u)
    new_u = [_rounded(value - boundary_u) for value in u_knots]
    if any(new != old - boundary_u for new, old in zip(new_u, u_knots)):
        raise ValueError("STEP chart U translation loses precision")
    poles = [[list(map(_q, surface.Pole(i, j).Coord())) for j in (1, 2, 3)] for i in (1, 2)]
    pc = [list(map(_q, target_pcurve.Pole(i).Coord())) for i in range(1, degree + 2)]
    a, b = pc[0][1], pc[-1][1]
    if b <= a:
        raise ValueError("STEP chart target V endpoints are not increasing")
    phi = [(pole[1] - a) / (b - a) for pole in pc]
    inverse = [_rounded(2 * Q(i, degree) - value) for i, value in enumerate(phi)]
    if not _increasing(phi) or not _increasing(inverse):
        raise ValueError("STEP chart maps are not strictly increasing onto the V interval")
    mapped, psi = _polynomial(phi), _polynomial(inverse)
    new_degree = 2 * degree
    exact_net, net = [], []
    for row in poles:
        axes = [_coefficients(_compose(_polynomial([pole[axis] for pole in row]), mapped), new_degree) for axis in range(3)]
        exact = list(map(list, zip(*axes)))
        exact_net.append(exact)
        net.append([list(map(_rounded, pole)) for pole in exact])
    if any(old[0] != new[0] or old[-1] != new[-1] for old, new in zip(poles, net)):
        raise ValueError("STEP chart changes a station endpoint pole")
    storage = max(sum(abs(a - b) for a, b in zip(old, new))
                  for old_row, new_row in zip(exact_net, net) for old, new in zip(old_row, new_row))
    target = [_polynomial([pole[axis] for pole in pc]) for axis in (0, 1)]
    target_exact = _surface_polynomial(poles, u_knots, target)
    target_new = [_polynomial([pole[axis] for pole in net[boundary]]) for axis in range(3)]
    opposite = 1 - boundary
    old_opposite = [_polynomial([pole[axis] for pole in poles[opposite]]) for axis in range(3)]
    new_opposite = [_compose(_polynomial([pole[axis] for pole in net[opposite]]), psi) for axis in range(3)]
    stored_bounds = {"surface": storage, "target": _bound(target_exact, target_new),
                     "opposite": _bound(old_opposite, new_opposite)}
    if any(bound > _BUDGET for bound in stored_bounds.values()):
        raise ValueError("STEP chart complete support exceeds the 1e-9 mm budget")
    ranges = [[min(pole[axis] for pole in pc), max(pole[axis] for pole in pc)] for axis in (0, 1)]
    old_errors = [_curve_error([pole[axis] for pole in pc]) for axis in (0, 1)]
    line_error = lambda origin, direction: (_ball(origin) + _Ball.interval(0, 1) * direction).error
    target_errors = [_curve_error([0, 0]), _curve_error([0, 1])]
    old_opposite_errors = [line_error(u_knots[opposite], 0), line_error(0, 1)]
    new_opposite_errors = [_curve_error([new_u[opposite]] * (degree + 1)), _curve_error(inverse)]
    serialized_net, serialization = [], Q(0)
    for row in net:
        parsed, error = _step_poles(row, real_format)
        serialized_net.append(parsed)
        serialization = max(serialization, error)
    parsed_inverse = [_step_value(value, real_format) for value in inverse]
    inverse_serialization = max(error for _, error in parsed_inverse)
    new_opposite_errors[1] = _curve_error([value for value, _ in parsed_inverse]) + inverse_serialization
    bounds = {
        "surface": stored_bounds["surface"] + _surface_error(poles, u_knots, [u_knots, v_knots], [0, 0])
                   + _surface_error(serialized_net, new_u, [new_u, v_knots], [0, 0]) + serialization,
        "target": stored_bounds["target"] + _surface_error(poles, u_knots, ranges, old_errors)
                  + _surface_error(serialized_net, new_u, [[Q(0), Q(0)], v_knots], target_errors) + serialization,
        "opposite": stored_bounds["opposite"]
                    + _surface_error(poles, u_knots, [[u_knots[opposite]] * 2, v_knots], old_opposite_errors)
                    + _surface_error(serialized_net, new_u, [[new_u[opposite]] * 2, v_knots], new_opposite_errors) + serialization,
    }
    if any(bound > _BUDGET for bound in bounds.values()):
        raise ValueError("STEP chart complete support exceeds the 1e-9 mm budget")
    return {"surface_poles": [[[float(value) for value in pole] for pole in row] for row in net],
            "surface_degrees": (1, new_degree), "u_knots": list(map(float, new_u)), "v_knots": [0., 1.],
            "opposite_poles": [[float(new_u[opposite]), float(value)] for value in inverse],
            "opposite_degree": degree, "opposite_knots": [float(first), float(last)],
            "phi": tuple(phi), "bounds": {key: math.nextafter(float(value), math.inf) for key, value in bounds.items()}}


def _derivative(polynomial):
    return [i * value for i, value in enumerate(polynomial)][1:]


def _restricted_range(polynomial):
    pieces = [_coefficients(_compose(polynomial, [Q(i, 64), Q(1, 64)]), len(polynomial) - 1) for i in range(64)]
    return min(min(piece) for piece in pieces), max(max(piece) for piece in pieces)


def _piecewise_curve_errors(poles, middle_multiplicity, segments):
    from OCP.BSplCLib import BSplCLib
    from OCP.TColgp import TColgp_Array1OfPnt2d
    from OCP.TColStd import TColStd_Array1OfReal, TColStd_Array2OfReal
    from OCP.gp import gp_Pnt2d

    def array(values):
        result = TColStd_Array1OfReal(1, len(values))
        for index, value in enumerate(values, 1):
            result.SetValue(index, float(value))
        return result

    points = TColgp_Array1OfPnt2d(1, len(poles))
    for index, point in enumerate(poles, 1):
        points.SetValue(index, gp_Pnt2d(*map(float, point)))
    degree = len(segments[0]) - 1
    errors = [Q(0), Q(0)]
    knots = array([0.] * (degree + 1) + [.5] * middle_multiplicity + [1.] * (degree + 1))
    for span, segment in enumerate(segments):
        start = Q(span, 2)
        cache = TColStd_Array2OfReal(1, degree + 1, 1, 3)
        BSplCLib.BuildCache_s(float(start), .5, False, degree, degree + 1 + span * middle_multiplicity,
                             knots, points, array([1.] * len(poles)), cache)
        parameter = (_Ball.interval(start, start + Q(1, 2)) - start) / Q(1, 2)
        for axis in (0, 1):
            actual = [_q(cache.Value(index, axis + 1)) for index in range(1, degree + 2)]
            bias = _bound([_polynomial([point[axis] for point in segment])], [actual])
            errors[axis] = max(errors[axis], _horner(list(map(_ball, actual)), parameter).error + bias)
    return errors


def _piecewise_surface_error(poles, u_knots, u_range, errors):
    degree = (len(poles[0]) - 1) // 2
    result = Q(0)
    for span in (0, 1):
        start = Q(span, 2)
        parameter = (_Ball.interval(start, start + Q(1, 2), errors[1]) - start) / Q(1, 2)
        local = [row[span * degree:span * degree + degree + 1] for row in poles]
        result = max(result, _surface_error(local, u_knots, [u_range, [Q(0), Q(1)]], [errors[0], parameter.error]))
    return result


def _unit_surface_error(poles, weights):
    if (weights[0] != weights[1] or any(abs(value - 1) > Q(1, 2**52) for row in weights for value in row)):
        raise ValueError("STEP cubic chart requires shared positive weights within one ULP of unity")
    denominator = _polynomial(weights[0])
    return max(_bound([_add(_polynomial([point[axis] * weight for point, weight in zip(row, weights[0])]),
                           _scale(_multiply(denominator, _polynomial([point[axis] for point in row])), -1))
                       for axis in range(3)], [[Q(0)]] * 3) / min(weights[0]) for row in poles)


def _rational_surface_error(poles, weights, u_knots, ranges, errors):
    from OCP.BSplSLib import BSplSLib
    from OCP.TColgp import TColgp_Array2OfPnt
    from OCP.TColStd import TColStd_Array1OfReal, TColStd_Array2OfReal
    from OCP.gp import gp_Pnt

    _unit_surface_error(poles, weights)
    points = TColgp_Array2OfPnt(1, 2, 1, 4)
    values = TColStd_Array2OfReal(1, 2, 1, 4)
    for i in range(2):
        for j in range(4):
            points.SetValue(i + 1, j + 1, gp_Pnt(*map(float, poles[i][j])))
            values.SetValue(i + 1, j + 1, float(weights[i][j]))
    def array(items):
        result = TColStd_Array1OfReal(1, len(items))
        for index, value in enumerate(items, 1):
            result.SetValue(index, float(value))
        return result
    cache = TColStd_Array2OfReal(1, 4, 1, 8)
    BSplSLib.BuildCache_s(float(u_knots[0] + Q(1, 2)), .5, .5, .5, False, False, 1, 3, 2, 4,
                         array([u_knots[0]] * 2 + [u_knots[1]] * 2), array([0.] * 4 + [1.] * 4), points, values, cache)
    actual = [[[Q(cache.Value(j + 1, i * 4 + axis + 1)) for j in range(4)] for i in range(2)] for axis in range(4)]
    if any(actual[3][1]):
        raise ValueError("STEP cubic chart rational denominator is not independent of U")
    normalized_u = [(value - u_knots[0] - Q(1, 2)) * 2 for value in ranges[0]]
    normalized_v = [(value - Q(1, 2)) * 2 for value in ranges[1]]
    interval_v = [ranges[1][0], ranges[1][1] - ranges[1][0]]
    interval_nv = [normalized_v[0], normalized_v[1] - normalized_v[0]]
    ideal_denominator = _compose(_polynomial(weights[0]), interval_v)
    actual_denominator = _compose(actual[3][0], interval_nv)
    minimum = min(_coefficients(ideal_denominator, 3)) * min(_coefficients(actual_denominator, 3))
    if minimum <= 0:
        raise ValueError("STEP cubic chart rational denominator can reach zero")
    bias = Q(0)
    for u, nu in zip(ranges[0], normalized_u):
        fraction = (u - u_knots[0]) / (u_knots[1] - u_knots[0])
        differences = []
        for axis in range(3):
            lower, upper = [_polynomial([point[axis] * weight for point, weight in zip(row, weights[0])]) for row in poles]
            ideal = _compose(_add(lower, _scale(_add(upper, _scale(lower, -1)), fraction)), interval_v)
            cached = _compose(_add(actual[axis][0], _scale(actual[axis][1], nu)), interval_nv)
            differences.append(_add(_multiply(cached, ideal_denominator), _scale(_multiply(ideal, actual_denominator), -1)))
        bias = max(bias, _bound(differences, [[Q(0)]] * 3) / minimum)
    u = (_Ball.interval(*ranges[0], errors[0]) - (u_knots[0] + Q(1, 2))) / Q(1, 2)
    v = (_Ball.interval(*ranges[1], errors[1]) - Q(1, 2)) / Q(1, 2)
    evaluated = [_horner([_horner(list(map(_ball, row)), v) for row in axis], u) for axis in actual]
    return bias + _world_error([value / evaluated[3] for value in evaluated[:3]])


def cubic_chart(surface, target_pcurve, first, last, boundary_u, *, real_format=None):
    if _rounding_mode() != 0:
        raise ValueError("STEP chart requires the current binary64 nearest rounding mode")
    if (surface.DynamicType().Name() != "Geom_BSplineSurface"
            or (surface.UDegree(), surface.VDegree()) != (1, 3)
            or surface.IsUPeriodic() or surface.IsVPeriodic()
            or (surface.NbUPoles(), surface.NbVPoles(), surface.NbUKnots(), surface.NbVKnots()) != (2, 4, 2, 2)
            or [surface.UMultiplicity(i) for i in (1, 2)] != [2, 2]
            or [surface.VMultiplicity(i) for i in (1, 2)] != [4, 4]):
        raise ValueError("STEP cubic chart requires a clamped degree [1,3] surface")
    if target_pcurve.DynamicType().Name() != "Geom2d_BSplineCurve":
        raise ValueError("STEP cubic chart requires a finite two-span C1 degree9 or degree10 PCurve")
    degree = target_pcurve.Degree()
    if (degree not in (9, 10)
            or target_pcurve.IsPeriodic() or target_pcurve.IsRational() or target_pcurve.NbPoles() != 2 * degree
            or target_pcurve.NbKnots() != 3 or [target_pcurve.Knot(i) for i in (1, 2, 3)] != [0., .5, 1.]
            or [target_pcurve.Multiplicity(i) for i in (1, 2, 3)] != [degree + 1, degree - 1, degree + 1]
            or any(target_pcurve.Weight(i) != 1 for i in range(1, 2 * degree + 1))):
        raise ValueError("STEP cubic chart requires a finite two-span C1 degree9 or degree10 PCurve")
    u_knots = [_q(surface.UKnot(i)) for i in (1, 2)]
    if (u_knots[1] - u_knots[0] != 1 or [surface.VKnot(i) for i in (1, 2)] != [0., 1.]
            or [_q(first), _q(last)] != [0, 1] or _q(boundary_u) not in u_knots):
        raise ValueError("STEP cubic chart requires exact unit spans, literal trim and a U boundary")
    boundary = u_knots.index(_q(boundary_u))
    new_u = [value - _q(boundary_u) for value in u_knots]
    pc = [list(map(_q, target_pcurve.Pole(i).Coord())) for i in range(1, 2 * degree + 1)]
    joint = [(a + b) / 2 for a, b in zip(pc[degree - 1], pc[degree])]
    source_segments = [pc[:degree] + [joint], [joint] + pc[degree:]]
    a, b = pc[0][1], pc[-1][1]
    if b <= a:
        raise ValueError("STEP cubic chart target V endpoints are not increasing")
    poles = [[list(map(_q, surface.Pole(i, j).Coord())) for j in range(1, 5)] for i in (1, 2)]
    weights = [[_q(surface.Weight(i, j)) for j in range(1, 5)] for i in (1, 2)]
    rationalization = _unit_surface_error(poles, weights)
    phi, inverse, pieces = [], [], []
    delta_bound = derivative_bound = storage = u_error = v_error = Q(0)
    for span, segment in enumerate(source_segments):
        parameter = [Q(span, 2), Q(1, 2)]
        coefficients = [(point[1] - a) / (b - a) for point in segment]
        psi = [2 * (parameter[0] + parameter[1] * Q(i, degree)) - value for i, value in enumerate(coefficients)]
        if any(y <= x for values in (coefficients, psi) for x, y in zip(values, values[1:])):
            raise ValueError("STEP cubic chart maps are not strictly increasing")
        mapped = _polynomial(coefficients)
        delta = _add(mapped, _scale(parameter, -1))
        delta_bound = max(delta_bound, *map(abs, _restricted_range(delta)))
        derivative_bound = max(derivative_bound, *map(abs, _restricted_range(_scale(_derivative(delta), 2))))
        u_error = max(u_error, *(abs(point[0] - _q(boundary_u)) for point in segment))
        v_error = max(v_error, *(abs(point[1] - value) for point, value in zip(segment, coefficients)))
        rows = []
        for row in poles:
            axes = []
            for axis in range(3):
                old = _polynomial([point[axis] for point in row])
                approximate = _add(_compose(old, parameter), _multiply(_compose(_derivative(old), parameter), delta))
                axes.append(_coefficients(approximate, degree + 2))
            exact = list(map(list, zip(*axes)))
            rounded = [list(map(_rounded, point)) for point in exact]
            storage = max(storage, max(sum(abs(x - y) for x, y in zip(old, new)) for old, new in zip(exact, rounded)))
            rows.append(rounded)
        phi.append(tuple(coefficients))
        inverse.append([[new_u[1 - boundary], _rounded(value)] for value in psi])
        pieces.append(rows)
    if any(pieces[0][row][-1] != pieces[1][row][0] for row in (0, 1)):
        raise ValueError("STEP cubic chart has no exact stored C0 join")
    net = [pieces[0][row] + pieces[1][row][1:] for row in (0, 1)]
    if any(old[0] != new[0] or old[-1] != new[-1] for old, new in zip(poles, net)):
        raise ValueError("STEP cubic chart changes station endpoint poles")
    u_lipschitz = max(sum(abs(a - b) for a, b in zip(poles[0][j], poles[1][j])) for j in range(4))
    v_lipschitz = max(3 * sum(abs(a - b) for a, b in zip(row[j], row[j + 1])) for row in poles for j in range(3))
    second = max(6 * sum(abs(row[j + 2][axis] - 2 * row[j + 1][axis] + row[j][axis]) for axis in range(3))
                 for row in poles for j in range(2))
    third = max(6 * sum(abs(row[3][axis] - 3 * row[2][axis] + 3 * row[1][axis] - row[0][axis]) for axis in range(3))
                for row in poles)
    remainder = second * delta_bound**2 / 2 + third * delta_bound**3 / 6
    parsed_net, serialization = [], Q(0)
    for row in net:
        values, error = _step_poles(row, real_format)
        parsed_net.append(values)
        serialization = max(serialization, error)
    inverse_poles = inverse[0] + inverse[1][1:]
    parsed_inverse, inverse_serialization = _step_poles(inverse_poles, real_format)
    inverse_segments = [parsed_inverse[:degree + 1], parsed_inverse[degree:]]
    inverse_errors = _piecewise_curve_errors(parsed_inverse, degree, inverse_segments)
    inverse_errors[1] += inverse_serialization + max(abs(point[1] - value)
        for span, segment in enumerate(source_segments) for i, point in enumerate(inverse[span])
        for value in [2 * (Q(span, 2) + Q(i, 2 * degree)) - phi[span][i]])
    original_errors = _piecewise_curve_errors(pc, degree - 1, source_segments)
    common = rationalization + remainder + storage + serialization
    old_opposite_errors = [(_ball(u_knots[1 - boundary]) + _Ball.interval(0, 1) * 0).error,
                           (_ball(0) + _Ball.interval(0, 1)).error]
    bounds = {
        "surface": common + _rational_surface_error(poles, weights, u_knots, [u_knots, [Q(0), Q(1)]], [Q(0), Q(0)])
                   + _piecewise_surface_error(parsed_net, new_u, new_u, [Q(0), Q(0)]),
        "target": common + u_lipschitz * u_error + v_lipschitz * v_error
                  + _rational_surface_error(poles, weights, u_knots, [[_q(boundary_u) - u_error, _q(boundary_u) + u_error], [a, b]], original_errors)
                  + _piecewise_surface_error(parsed_net, new_u, [Q(0), Q(0)], [_curve_error([0, 0]), _curve_error([0, 1])]),
        "opposite": common + v_lipschitz * delta_bound * derivative_bound
                    + _rational_surface_error(poles, weights, u_knots, [[u_knots[1 - boundary]] * 2, [Q(0), Q(1)]], old_opposite_errors)
                    + _piecewise_surface_error(parsed_net, new_u, [new_u[1 - boundary]] * 2, inverse_errors),
    }
    if any(value > _BUDGET for value in bounds.values()):
        raise ValueError("STEP cubic chart complete serialized support exceeds the 1e-9 mm budget")
    return {"surface_poles": [[[float(value) for value in point] for point in row] for row in net],
            "surface_degrees": (1, degree + 2), "u_knots": list(map(float, new_u)), "v_knots": [0., .5, 1.],
            "opposite_poles": [[float(value) for value in point] for point in inverse_poles],
            "opposite_degree": degree, "opposite_knots": [0., .5, 1.], "phi": tuple(phi),
            "bounds": {key: math.nextafter(float(value), math.inf) for key, value in bounds.items()},
            "approximation": "piecewise first-order Taylor chart with complete remainder bound",
            "remainder_bound_mm": math.nextafter(float(remainder), math.inf),
            "rationalization_bound_mm": math.nextafter(float(rationalization), math.inf)}
