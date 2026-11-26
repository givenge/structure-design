"""Unit and failure boundaries for the shared named-parameter evaluator."""
import math

import pytest
from pydantic import ValidationError

from app.expressions import NamedParameter, Quantity, evaluate_expression, expression_references, resolve_named_parameters, resolve_parameter_expressions


def parameter(name, expression, unit="mm", value=None):
    return NamedParameter(name=name, expression=expression, unit=unit, value=value)


@pytest.mark.parametrize("expression,value,dimension", [
    ("20 mm", 20, (1, 0)), ("2cm + .5 m", 520, (1, 0)),
    ("1 in", 25.4, (1, 0)), ("2 * in", 50.8, (1, 0)),
    ("1 rad + 90 deg", 180 / math.pi + 90, (0, 1)),
    ("-(2 + 3) / +2", -2.5, (0, 0)), ("1e2mm / (2 * scalar)", 50, (1, 0)),
    ("(2 mm * 3 cm) / 5 mm", 12, (1, 0)),
    ("(2 mm * 3 mm) / (4 deg * 5 deg)", .3, (2, -2)),
])
def test_explicit_units_arithmetic_and_intermediate_dimensions(expression, value, dimension):
    result = evaluate_expression(expression, {})
    assert result.value == pytest.approx(value)
    assert result.dimension == dimension


def test_named_dependencies_are_order_independent_and_use_base_units():
    definitions = [parameter("depth", "width / 2", "cm"), parameter("width", "base + gap", "in"),
                   parameter("gap", "2 mm"), parameter("base", "1 in", "cm"),
                   parameter("ratio", "width / depth", "scalar"), parameter("turn", "1 rad", "deg")]
    values = resolve_named_parameters(definitions)
    assert values["width"] == Quantity(27.4, (1, 0))
    assert values["depth"].value == pytest.approx(13.7)
    assert [item.value for item in definitions] == pytest.approx([1.37, 27.4 / 25.4, 2, 2.54, 2, 180 / math.pi])
    definitions[3].expression = "3 cm"
    updated = resolve_named_parameters(definitions)
    assert updated["width"].value == 32 and updated["depth"].value == 16


@pytest.mark.parametrize("expression,code", [
    ("1 mm + 1 deg", "unit_mismatch"), ("1 mm + 1", "unit_mismatch"),
    ("missing + 1 mm", "unknown_parameter: missing"), ("1 mm / (2 - 2)", "division_by_zero"),
    ("1e309 mm", "non_finite_expression"), ("1e308 * 10 mm", "non_finite_expression"),
    ("9" * 400, "non_finite_expression"), ("__import__('os').system('echo bad')", "invalid_expression"),
    ("width.value", "invalid_expression"), ("width[0]", "invalid_expression"),
    ("2 ** 10", "invalid_expression"), ("2 // 1", "invalid_expression"),
    ("True", "invalid_expression"), ("None", "invalid_expression"), ("[1, 2]", "invalid_expression"),
    ("1 < 2", "invalid_expression"), ("1 # mm", "invalid_expression"),
    ("1;2", "invalid_expression"), ("lambda: 1", "invalid_expression"),
    ("0xff", "invalid_expression"), ("1_000", "invalid_expression"),
    ("1 mm mm", "invalid_expression"), ("1 width", "invalid_expression"),
    ("1 2", "invalid_expression"), ("1\t2", "invalid_expression"),
    ("_unit_in", "invalid_expression"), ("", "invalid_expression"),
    ("(", "invalid_expression"), ("1" * 513, "invalid_expression"),
    ("+".join(["1"] * 50), "expression_budget"),
])
def test_expression_failure_boundaries(expression, code):
    with pytest.raises(ValueError, match=code):
        evaluate_expression(expression, {})


@pytest.mark.parametrize("definitions,code", [
    ([parameter("base", "base + 1 mm")], "parameter_cycle: base -> base"),
    ([parameter("base", "depth"), parameter("depth", "base")], "parameter_cycle: base -> depth -> base"),
    ([parameter("base", "1 deg")], "unit_mismatch"),
    ([parameter("base", "1 mm"), parameter("base", "2 mm")], "duplicate_parameter"),
    ([parameter("base", "missing")], "unknown_parameter: missing"),
    ([parameter("base", "bad(")], "参数 base: invalid_expression"),
])
def test_named_errors_are_explicit_and_do_not_write_partial_values(definitions, code):
    valid = parameter("good", "2 mm", value=9)
    definitions = [valid, *definitions]
    original = [item.model_dump() for item in definitions]
    with pytest.raises(ValueError, match=code):
        resolve_named_parameters(definitions)
    assert [item.model_dump() for item in definitions] == original


@pytest.mark.parametrize("name", ["mm", "cm", "m", "in", "deg", "rad", "scalar", "class", "True", "_unit_in",
                                   "1bad", "bad-name", "é", "x" * 65, "width\n"])
def test_names_reject_units_keywords_and_non_identifiers(name):
    with pytest.raises(ValidationError):
        parameter(name, "1 mm")


def test_parameter_budget_and_schema_strictness():
    with pytest.raises(ValueError, match="parameter_budget"):
        resolve_named_parameters([parameter(f"p{i}", "1 mm") for i in range(101)])
    for patch in ({"expression": 2}, {"value": True}, {"value": float("nan")}, {"extra": 1}, {"unit": "kg"}):
        with pytest.raises(ValidationError):
            NamedParameter.model_validate({"name": "base", "expression": "1 mm", "unit": "mm", **patch})
    chain = [parameter(f"p{i}", f"p{i+1}" if i < 99 else "1 mm") for i in range(100)]
    assert len(resolve_named_parameters(chain)) == 100


def test_explicit_dimension_tokens_and_joint_dependency_resolution():
    source = "feature:_dimension_0-root.length"
    assert evaluate_expression(f"${{{source}}} / 2 + 1 mm", {source: Quantity(8, (1, 0))}) == Quantity(5, (1, 0))
    assert expression_references("${feature:left.length} + base + ${feature:left.length}") == ["feature:left.length", "base"]
    values = resolve_parameter_expressions({
        "feature:right.length": ("${sketch:profile.radius} * 2", "mm"),
        "sketch:profile.radius": ("base / 4", "mm"),
        "base": ("${feature:left.length} * 5", "cm"),
    }, {"feature:left.length": Quantity(4, (1, 0)), "feature:right.length": Quantity(999, (1, 0))})
    assert values == {"base": Quantity(20, (1, 0)), "sketch:profile.radius": Quantity(5, (1, 0)), "feature:right.length": Quantity(10, (1, 0))}
    with pytest.raises(ValueError, match=r"parameter_cycle: base -> feature:left.length -> base"):
        resolve_parameter_expressions({"base": ("${feature:left.length}", "mm"),
            "feature:left.length": ("base", "mm")}, {"feature:left.length": Quantity(5, (1, 0))})
    chain = {f"p{i}": (f"p{i+1}" if i < 299 else "1 mm", "mm") for i in range(300)}
    assert len(resolve_parameter_expressions(chain, {})) == 300
    with pytest.raises(ValueError, match="parameter_budget"):
        resolve_parameter_expressions({**chain, "extra": ("1 mm", "mm")}, {})


@pytest.mark.parametrize("expression", ["${feature:left.length}.value", "${feature:left.length}[0]",
    "${feature:left.length}()", "${feature:left.length.extra}", "${feature:left.}", "${feature:.length}",
    "${sketch:profile.é}", "${other:left.length}", "${feature:left.length} _dimension_0", "_dimension_99"])
def test_dimension_reference_cannot_introduce_executable_syntax(expression):
    with pytest.raises(ValueError, match="invalid_expression"):
        evaluate_expression(expression, {})
    with pytest.raises(ValidationError):
        parameter("_dimension_0", "1 mm")
