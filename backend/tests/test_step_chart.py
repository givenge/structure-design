from fractions import Fraction as Q
import math

import pytest
from OCP.Geom import Geom_BSplineCurve, Geom_BSplineSurface
from OCP.Geom2d import Geom2d_BSplineCurve
from OCP.BSplCLib import BSplCLib
from OCP.TColgp import TColgp_Array1OfPnt, TColgp_Array1OfPnt2d, TColgp_Array2OfPnt
from OCP.TColStd import TColStd_Array1OfInteger, TColStd_Array1OfReal, TColStd_Array2OfReal
from OCP.gp import gp_Pnt, gp_Pnt2d

import app.step_chart as step_chart
from app.step_chart import _Ball, _bound, _compose, _polynomial, _q, _rounded, smooth_chart


# Actual native bases captured in p93-loft-support-degree3-20261111-01/native-family-01.
# These tests only construct their spline objects; they run no CAD or STEP reader.
_NATIVE_PC = {
    4: [[4., 5.551115123125783e-17], [3.9999999999999987, .25], [4.000000000000002, .49999995882335113],
        [3.999999999999999, .7500000000000002], [4., 1.]],
    6: [[4., -5.551115123125783e-17], [4.0000000000000036, .1666666666666674],
        [3.9999999999999836, .333333223333792], [4.000000000000017, .5000001209988405],
        [3.9999999999999902, .6666665566671262], [4.000000000000004, .8333333333333339], [4., 1.]],
    11: [[4., -1.1102230246251565e-16], [3.9999999999999676, .09090909090909652],
         [4.00000000000012, .18181766046182496], [3.9999999999997855, .2727289795162304],
         [4.000000000000266, .3636327296373146], [3.999999999999731, .45455055149688545],
         [4.000000000000264, .5454494485030849], [3.99999999999974, .6363672703627505],
         [4.000000000000213, .7272710204837143], [3.9999999999998805, .8181823395382015],
         [4.000000000000037, .9090909090908981], [4., 1.]],
}


def _array(values, integer=False):
    result = (TColStd_Array1OfInteger if integer else TColStd_Array1OfReal)(1, len(values))
    for i, value in enumerate(values, 1):
        result.SetValue(i, value)
    return result


def _objects(degree=4, *, transform=lambda p: p, pc_transform=lambda p: p, u_knots=(3., 4.),
             v_knots=(0., 1.), pc_weights=None, surface_weights=None):
    middle, end, height = {4: (8.999999499999998, 7.9999995, 4.5),
                           6: (8.499999500000001, 6.9999995, 4.500000000000001),
                           11: (5.999999500000002, 9.9999995, 4.)}[degree]
    end_height = 8. if degree == 11 else 9.
    rows = [[[0., 0., 0.], [0., 0., height], [0., 0., end_height]],
            [[9.9999995, 0., 0.], [middle, 0., height], [end, 0., end_height]]]
    poles = TColgp_Array2OfPnt(1, 2, 1, 3)
    for i, row in enumerate(rows, 1):
        for j, point in enumerate(row, 1):
            poles.SetValue(i, j, gp_Pnt(*transform(point)))
    args = (poles, _array(u_knots), _array(v_knots), _array([2, 2], True), _array([3, 3], True), 1, 2, False, False)
    if surface_weights:
        weights = TColStd_Array2OfReal(1, 2, 1, 3)
        for i, row in enumerate(surface_weights, 1):
            for j, value in enumerate(row, 1):
                weights.SetValue(i, j, value)
        args = (poles, weights, *args[1:])
    surface = Geom_BSplineSurface(*args)
    points = [pc_transform(list(point)) for point in _NATIVE_PC[degree]]
    pc_poles = TColgp_Array1OfPnt2d(1, degree + 1)
    for i, point in enumerate(points, 1):
        pc_poles.SetValue(i, gp_Pnt2d(*point))
    pc_args = (pc_poles, _array(v_knots), _array([degree + 1] * 2, True), degree, False)
    if pc_weights:
        pc_args = (pc_poles, _array(pc_weights), *pc_args[1:])
    return surface, Geom2d_BSplineCurve(*pc_args)


@pytest.mark.parametrize("degree", [4, 6, 11])
def test_actual_native_bases_have_complete_dynamic_bounds_and_unchanged_stations(degree):
    surface, pc = _objects(degree)
    before = [[surface.Pole(i, j).Coord() for j in (1, 2, 3)] for i in (1, 2)]
    pc_before = [pc.Pole(i).Coord() for i in range(1, degree + 2)]
    chart = smooth_chart(surface, pc, 0., 1., 4.)
    assert chart["surface_degrees"] == (1, 2 * degree)
    assert chart["u_knots"] == [-1., 0.] and chart["v_knots"] == [0., 1.]
    assert chart["opposite_poles"][0] == [-1., 0.] and chart["opposite_poles"][-1] == [-1., 1.]
    assert all(0 < bound < 1e-9 for bound in chart["bounds"].values())
    assert chart["phi"][0] == 0 and chart["phi"][-1] == 1
    for old, new in zip(before, chart["surface_poles"]):
        assert tuple(new[0]) == old[0] and tuple(new[-1]) == old[-1]
    assert before == [[surface.Pole(i, j).Coord() for j in (1, 2, 3)] for i in (1, 2)]
    assert pc_before == [pc.Pole(i).Coord() for i in range(1, degree + 2)]


@pytest.mark.parametrize("degree", [4, 6, 11])
def test_translated_and_resized_actual_bases_are_recomputed(degree):
    original = smooth_chart(*_objects(degree), 0., 1., 4.)
    surface, pc = _objects(degree, transform=lambda p: [2 * p[0] + 3, p[1] - 4, 1.25 * p[2] + 5],
                           pc_transform=lambda p: [p[0] + 8, p[1]], u_knots=(11., 12.))
    changed = smooth_chart(surface, pc, 0., 1., 12.)
    assert changed["surface_poles"] != original["surface_poles"]
    assert changed["bounds"] != original["bounds"]
    assert changed["surface_poles"][0][0] == [3., -4., 5.]
    assert all(bound < 1e-9 for bound in changed["bounds"].values())


def test_target_can_be_the_lower_u_boundary():
    surface, pc = _objects(pc_transform=lambda p: [7 - p[0], p[1]])
    # Reverse the two physical rows while retaining the actual U knot span.
    surface.UReverse()
    chart = smooth_chart(surface, pc, 0., 1., 3.)
    assert chart["u_knots"] == [0., 1.]
    assert all(pole[0] == 1 for pole in chart["opposite_poles"])
    assert all(bound < 1e-9 for bound in chart["bounds"].values())


@pytest.mark.parametrize("kwargs, message", [
    ({"u_knots": (3., 5.)}, "unit U span"),
    ({"v_knots": (0., 2.)}, "literal trim"),
    ({"pc_weights": [1., 1., 2., 1., 1.]}, "nonrational"),
    ({"surface_weights": [[1., 1., 1.], [1., 2., 1.]]}, "nonrational"),
])
def test_unsupported_basis_qualifications_are_rejected(kwargs, message):
    with pytest.raises(ValueError, match=message):
        smooth_chart(*_objects(**kwargs), 0., 1., 4. if "u_knots" not in kwargs else 5.)


@pytest.mark.parametrize("first,last,boundary,message", [
    (.1, 1., 4., "literal trim"),
    (0., 1., 3.5, "U boundary"),
    (0., math.inf, 4., "non-finite"),
])
def test_literal_domain_and_boundary_must_match(first, last, boundary, message):
    with pytest.raises(ValueError, match=message):
        smooth_chart(*_objects(), first, last, boundary)


def test_nonmonotone_map_is_rejected():
    surface, pc = _objects(pc_transform=lambda p: [p[0], 1.2 if .4 < p[1] < .6 else p[1]])
    with pytest.raises(ValueError, match="strictly increasing"):
        smooth_chart(surface, pc, 0., 1., 4.)


@pytest.mark.parametrize("kwargs", [
    {"pc_transform": lambda p: [p[0] + 1e-5, p[1]]},
    {"pc_transform": lambda p: [p[0], p[1] + (.001 if .4 < p[1] < .6 else 0)]},
    {"transform": lambda p: [p[0] + 1e8, p[1], p[2]]},
])
def test_actual_error_budget_rejects_changed_u_inverse_residual_and_large_roundoff(kwargs):
    with pytest.raises(ValueError, match="1e-9 mm budget"):
        smooth_chart(*_objects(**kwargs), 0., 1., 4.)


def test_exact_polynomial_composition_bound_includes_endpoint_and_interior_terms():
    square = _polynomial([Q(0), Q(0), Q(1)])
    assert _compose(square, [Q(2), Q(3)]) == [4, 12, 9]
    assert _bound([square], [[Q(0), Q(1)]]) == Q(1, 2)


def test_roundoff_arithmetic_rounds_error_outward_and_rejects_invalid_operations():
    exact_error = Q(1, 2**53) + Q(1, 2**1022)
    result = _Ball.constant(.5) + .5
    assert result.lo == result.hi == 1 and result.error >= exact_error
    assert _rounded(Q(1) + Q(1, 2**53)) == 1
    with pytest.raises(ValueError, match="denominator"):
        _Ball.constant(1) / _Ball.interval(-1, 1)
    with pytest.raises(ValueError, match="overflow"):
        _Ball.constant(float.fromhex("0x1.fffffffffffffp+1023")) * 2
    with pytest.raises(ValueError, match="nonnormal"):
        _rounded(Q(1, 2**1074))
    with pytest.raises(ValueError, match="non-finite"):
        _q(math.nan)


def test_current_non_nearest_rounding_mode_is_rejected(monkeypatch):
    monkeypatch.setattr(step_chart, "_rounding_mode", lambda: 1)
    with pytest.raises(ValueError, match="current binary64 nearest"):
        smooth_chart(*_objects(), 0., 1., 4.)


def test_degree11_curve_cache_matches_actual_kernel_coefficients():
    _, pc = _objects(11)
    cache = TColStd_Array2OfReal(1, 12, 1, 3)
    BSplCLib.BuildCache_s(0., 1., False, 11, 12, _array([0.] * 12 + [1.] * 12),
                         pc.Poles(), _array([1.] * 12), cache)
    for axis in (0, 1):
        poles = [pc.Pole(i).Coord()[axis] for i in range(1, 13)]
        factor = Q(1)
        for order, value in enumerate(step_chart._bohm_constants(poles, Q(0))):
            assert _rounded(value * factor) == Q(cache.Value(order + 1, axis + 1))
            factor = _rounded(factor * _rounded(Q(1, order + 1)))
        assert step_chart._curve_error(poles) < Q(1, 10**12)


def _cubic_objects(degree=10, *, weights=(1., 1.0000000000000002, .9999999999999998, 1.)):
    # Captured from the four-section public native specimen on 2026-11-12.
    pc_values = [[4., 5.551115123125783e-17], [4.000000000000108, .05000000000000645],
                 [3.999999999999574, .0999996603273845], [4.000000000000911, .15000078561625105],
                 [3.999999999998624, .1999987132248194], [4.000000000001569, .25000120884399296],
                 [3.9999999999986486, .29999918803924136], [4.000000000000842, .35000031450850017],
                 [3.9999999999996563, .39999994691276003], [4.000000000000059, .45000001424992914],
                 [3.999999999999986, .5500000232500771], [3.9999999999999565, .599999992067013],
                 [4.000000000000189, .6500001486144212], [3.9999999999996123, .6999998544809624],
                 [4.0000000000005205, .7500000868990617], [3.9999999999995057, .8000001797388828],
                 [4.000000000000329, .8499997879830132], [3.999999999999854, .9000001705479005],
                 [4.0000000000000355, .9500000000000128], [4., 1.]]
    if degree == 9:
        pc_values = [[4., 0.], [3.9999999999999725, .05555555555555363],
            [4.000000000000123, .11111090288456929], [3.999999999999747, .16666707688476218],
            [4.000000000000288, .22222165945173422], [3.9999999999997993, .2777781975176062],
            [4.000000000000079, .333333133666956], [3.999999999999992, .3888889348335699],
            [3.999999999999998, .4444444506035983], [3.9999999999999987, .5555555670434614],
            [4.0000000000000195, .6111111314600897], [3.999999999999939, .6666666795334906],
            [4.000000000000105, .7222222271159373], [3.999999999999893, .7777777882938822],
            [4.000000000000064, .8333333573717489], [3.9999999999999765, .8888889129999782],
            [4.000000000000006, .9444444444444409], [4., 1.]]
    widths, heights = {
        9: ([11.9999995, 7.555555055555528, 11.111110611111128, 11.9999995], [0., 4.000000000000001, 8., 12.]),
        10: ([9.9999995, 5.55555505555555, 9.111110611111114, 9.9999995], [0., 2.666666666666666, 5.333333333333334, 8.]),
    }[degree]
    net, w = TColgp_Array2OfPnt(1, 2, 1, 4), TColStd_Array2OfReal(1, 2, 1, 4)
    for i in (1, 2):
        for j, (x, z) in enumerate(zip(widths, heights), 1):
            net.SetValue(i, j, gp_Pnt(x if i == 2 else 0., 0., z))
            w.SetValue(i, j, weights[j - 1])
    surface = Geom_BSplineSurface(net, w, _array([3., 4.]), _array([0., 1.]),
                                  _array([2, 2], True), _array([4, 4], True), 1, 3, False, False)
    points = TColgp_Array1OfPnt2d(1, 2 * degree)
    for i, value in enumerate(pc_values, 1):
        points.SetValue(i, gp_Pnt2d(*value))
    pc = Geom2d_BSplineCurve(points, _array([0., .5, 1.]), _array([degree + 1, degree - 1, degree + 1], True), degree, False)
    return surface, pc


@pytest.mark.parametrize("degree", [9, 10])
def test_cubic_two_span_chart_preserves_stations_and_original_weights(degree):
    surface, pc = _cubic_objects(degree)
    before = [[surface.Pole(i, j).Coord() for j in range(1, 5)] for i in (1, 2)]
    weights = [[surface.Weight(i, j) for j in range(1, 5)] for i in (1, 2)]
    chart = step_chart.cubic_chart(surface, pc, 0., 1., 4.)
    assert chart["surface_degrees"] == (1, degree + 2) and chart["v_knots"] == [0., .5, 1.]
    assert chart["opposite_degree"] == degree and len(chart["opposite_poles"]) == 2 * degree + 1
    assert chart["phi"][0][0] == 0 and chart["phi"][-1][-1] == 1
    assert all(bound < 1e-9 for bound in chart["bounds"].values())
    assert chart["rationalization_bound_mm"] < 1e-12 and chart["remainder_bound_mm"] < 1e-12
    for old, new in zip(before, chart["surface_poles"]):
        assert tuple(new[0]) == old[0] and tuple(new[-1]) == old[-1]
    assert before == [[surface.Pole(i, j).Coord() for j in range(1, 5)] for i in (1, 2)]
    assert weights == [[surface.Weight(i, j) for j in range(1, 5)] for i in (1, 2)]


def test_cubic_chart_rejects_weights_outside_proved_unit_surrogate():
    with pytest.raises(ValueError, match="one ULP"):
        step_chart.cubic_chart(*_cubic_objects(weights=(1., 1.001, 1., 1.)), 0., 1., 4.)


def test_serialization_margin_rejects_a_prewrite_only_near_budget_chart(monkeypatch):
    surface, pc = _objects(transform=lambda p: [p[0] + 1234.0000000004999, p[1], p[2]])
    with monkeypatch.context() as local:
        local.setattr(step_chart, "_step_value", lambda value, real_format=None: (_q(value), Q(0)))
        assert all(bound < 1e-9 for bound in smooth_chart(surface, pc, 0., 1., 4.)["bounds"].values())
    with pytest.raises(ValueError, match="1e-9 mm budget"):
        smooth_chart(surface, pc, 0., 1., 4.)


@pytest.mark.parametrize("value", [0., 1234.0000000004999, -1234.0000000004999,
    1e-99, -1e-99, math.nextafter(1e-99, 0.), math.nextafter(1e99, 0.), 1e99,
    1.2345678901234567e-100, -1.2345678901234567e100])
def test_bounded_step_format_covers_buffer_limits_and_parser_error(value):
    precision = ".16E" if 1e-99 <= abs(value) < 1e99 else ".15E"
    serialized = format(value, precision)
    parsed, error = step_chart._step_value(value, "bounded-17")
    assert len(serialized) <= 23 and parsed == _q(float(serialized))
    assert error >= abs(parsed - _q(value))
    if 1e-99 <= abs(value) < 1e99:
        assert parsed == _q(value)


def test_step_format_must_match_an_explicit_writer_choice():
    with pytest.raises(ValueError, match="unsupported STEP real format"):
        step_chart._step_value(1., "%.17E")


@pytest.mark.parametrize("scale", [1., 1000.])
def test_oblique_station_explicit_trim_has_full_bounds_and_keeps_its_native_poles(scale):
    points = [[27.07106781186548, 3.07106781186547, 5.],
              [21.414213562373103, 8.727922061357855, 5.]]
    net = TColgp_Array1OfPnt(1, 2)
    for index, point in enumerate(points, 1):
        net.SetValue(index, gp_Pnt(*[value * scale for value in point]))
    curve = Geom_BSplineCurve(net, _array([0., 1.]), _array([2, 2], True), 1, False)
    before = [curve.Pole(i).Coord() for i in (1, 2)]
    if scale == 1000.:
        with pytest.raises(ValueError, match="1e-9 mm budget"):
            step_chart.finite_station_trim(curve, 0., 1., real_format="bounded-17")
    else:
        chart = step_chart.finite_station_trim(curve, 0., 1., real_format="bounded-17")
        assert chart["poles"] == points and chart["interval"] == [0., 1.]
        assert chart["knots"] == [-2.**-40, 1. + 2.**-40]
        assert 0 < chart["bounds"]["stored"] < chart["bounds"]["complete"] < 1e-9
        assert all(chart["bounds"][key] > 0 for key in ("native_evaluator", "parsed_evaluator", "serialization"))
        with pytest.raises(ValueError, match="original clamped literal"):
            step_chart.finite_station_trim(curve, .1, 1., real_format="bounded-17")
        with pytest.raises(ValueError, match="bounded-17 basis"):
            step_chart.finite_station_trim(curve, 0., 1., real_format=None)
    assert before == [curve.Pole(i).Coord() for i in (1, 2)]
    assert [curve.Knot(i) for i in (1, 2)] == [0., 1.]
