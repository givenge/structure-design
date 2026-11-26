"""Bounded arithmetic for version-bound engineering parameters."""
import ast
from dataclasses import dataclass
import io
import keyword
import math
import re
import tokenize
from collections.abc import Mapping, Sequence
from typing import Literal

from pydantic import Field, model_validator

from .base import StrictModel


@dataclass(frozen=True)
class Quantity:
    value: float
    dimension: tuple[int, int]

    def __post_init__(self):
        if not math.isfinite(self.value):
            raise ValueError("non_finite_expression: 表达式结果必须有限")


UNITS = {
    "mm": Quantity(1.0, (1, 0)), "cm": Quantity(10.0, (1, 0)),
    "m": Quantity(1000.0, (1, 0)), "in": Quantity(25.4, (1, 0)),
    "deg": Quantity(1.0, (0, 1)), "rad": Quantity(180.0 / math.pi, (0, 1)),
    "scalar": Quantity(1.0, (0, 0)),
}
_NUMBER = re.compile(r"(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?\Z", re.ASCII)
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z", re.ASCII)
_DIMENSION_REFERENCE = re.compile(r"\$\{((?:feature|sketch):[A-Za-z0-9_-]{1,100}\.[A-Za-z0-9_-]{1,100})\}", re.ASCII)


class NamedParameter(StrictModel):
    name: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    expression: str = Field(min_length=1, max_length=512)
    unit: Literal["mm", "cm", "m", "in", "deg", "rad", "scalar"]
    value: float | None = None

    @model_validator(mode="after")
    def parameter_name(self):
        if not _NAME.fullmatch(self.name):
            raise ValueError(f"invalid_parameter_name: {self.name!r}")
        if self.name in UNITS or keyword.iskeyword(self.name) or self.name == "_unit_in" or self.name.startswith("_dimension_"):
            raise ValueError(f"reserved_parameter_name: {self.name}")
        return self


def _parse(expression: str) -> ast.expr:
    if not isinstance(expression, str) or not 1 <= len(expression) <= 512:
        raise ValueError("invalid_expression: 表达式长度须为1–512")
    if re.search(r"\b_dimension_[A-Za-z0-9_]*\b", _DIMENSION_REFERENCE.sub(" ", expression), re.ASCII):
        raise ValueError("invalid_expression: 保留的尺寸引用内部名称")
    references = {}

    def dimension_token(match):
        name = f"_dimension_{len(references)}"
        references[name] = match[1]
        return name

    expression = _DIMENSION_REFERENCE.sub(dimension_token, expression)
    tokens = []
    previous = None
    try:
        for token in tokenize.generate_tokens(io.StringIO(expression.strip()).readline):
            if token.type in (tokenize.NEWLINE, tokenize.NL, tokenize.ENDMARKER):
                continue
            if token.type == tokenize.NUMBER and _NUMBER.fullmatch(token.string):
                tokens.append(token.string)
            elif token.type == tokenize.NAME and _NAME.fullmatch(token.string):
                if token.string == "_unit_in":
                    raise ValueError("invalid_expression: 保留的单位内部名称")
                name = "_unit_in" if token.string == "in" else token.string
                if previous == tokenize.NUMBER and token.string in UNITS:
                    tokens[-1] = f"({tokens[-1]} * {name})"
                else:
                    tokens.append(name)
            elif token.type == tokenize.OP and token.string in ("+", "-", "*", "/", "(", ")"):
                tokens.append(token.string)
            else:
                raise ValueError("invalid_expression: 仅支持数字、单位、参数名和四则运算")
            previous = token.type
        tree = ast.parse(" ".join(tokens), mode="eval").body
    except (tokenize.TokenError, IndentationError, SyntaxError, RecursionError) as exc:
        raise ValueError("invalid_expression: 表达式语法无效") from exc
    nodes = list(ast.walk(tree))
    if len(nodes) > 128:
        raise ValueError("expression_budget: 表达式最多128个语法节点")
    allowed = (ast.Constant, ast.Name, ast.BinOp, ast.UnaryOp, ast.Add, ast.Sub,
               ast.Mult, ast.Div, ast.UAdd, ast.USub, ast.Load)
    if any(not isinstance(node, allowed) for node in nodes):
        raise ValueError("invalid_expression: 仅支持四则运算")
    for node in nodes:
        if isinstance(node, ast.Name) and node.id in references:
            node.id = references[node.id]
    return tree


def _evaluate(node: ast.expr, values: Mapping[str, Quantity]) -> Quantity:
    if isinstance(node, ast.Constant):
        if type(node.value) not in (int, float):
            raise ValueError("invalid_expression: 常量必须是数字")
        try:
            return Quantity(float(node.value), (0, 0))
        except OverflowError as exc:
            raise ValueError("non_finite_expression: 数值常量超出有限范围") from exc
    if isinstance(node, ast.Name):
        name = "in" if node.id == "_unit_in" else node.id
        if name in UNITS:
            return UNITS[name]
        if name not in values:
            raise ValueError(f"unknown_parameter: {name}")
        return values[name]
    if isinstance(node, ast.UnaryOp):
        result = _evaluate(node.operand, values)
        return Quantity(-result.value if isinstance(node.op, ast.USub) else result.value, result.dimension)
    left, right = _evaluate(node.left, values), _evaluate(node.right, values)
    if isinstance(node.op, (ast.Add, ast.Sub)):
        if left.dimension != right.dimension:
            raise ValueError("unit_mismatch: 加减两侧单位维度必须一致")
        return Quantity(left.value + (right.value if isinstance(node.op, ast.Add) else -right.value), left.dimension)
    if isinstance(node.op, ast.Mult):
        return Quantity(left.value * right.value, tuple(a + b for a, b in zip(left.dimension, right.dimension)))
    if right.value == 0:
        raise ValueError("division_by_zero: 表达式除数为零")
    return Quantity(left.value / right.value, tuple(a - b for a, b in zip(left.dimension, right.dimension)))


def evaluate_expression(expression: str, values: Mapping[str, Quantity]) -> Quantity:
    return _evaluate(_parse(expression), values)


def expression_references(expression: str) -> list[str]:
    return list(dict.fromkeys(node.id for node in ast.walk(_parse(expression)) if isinstance(node, ast.Name)
                             and node.id not in UNITS and node.id != "_unit_in"))


def resolve_parameter_expressions(definitions: Mapping[str, tuple[str, str]],
                                  constants: Mapping[str, Quantity]) -> dict[str, Quantity]:
    if len(definitions) > 300:
        raise ValueError("parameter_budget: 最多300个参数与尺寸绑定")
    trees = {}
    for name, (expression, _) in definitions.items():
        try:
            trees[name] = _parse(expression)
        except ValueError as exc:
            raise ValueError(f"参数 {name}: {exc}") from exc
    values, path = {}, []

    def resolve(name):
        if name in values:
            return values[name]
        if name not in definitions:
            if name in constants:
                return constants[name]
            raise ValueError(f"unknown_parameter: {name}")
        if name in path:
            raise ValueError(f"parameter_cycle: {' -> '.join(path[path.index(name):] + [name])}")
        path.append(name)
        try:
            refs = dict.fromkeys(node.id for node in ast.walk(trees[name]) if isinstance(node, ast.Name)
                                 and node.id not in UNITS and node.id != "_unit_in")
            result = _evaluate(trees[name], {ref: resolve(ref) for ref in refs})
            unit = definitions[name][1]
            if result.dimension != UNITS[unit].dimension:
                raise ValueError(f"unit_mismatch: 声明单位为{unit}")
            values[name] = result
            return result
        except ValueError as exc:
            raise ValueError(f"参数 {name}: {exc}") from exc
        finally:
            path.pop()

    for name in definitions:
        resolve(name)
    return values


def resolve_named_parameters(parameters: Sequence[NamedParameter]) -> dict[str, Quantity]:
    if len(parameters) > 100:
        raise ValueError("parameter_budget: 最多100个命名参数")
    definitions = {item.name: (item.expression, item.unit) for item in parameters}
    if len(definitions) != len(parameters):
        raise ValueError("duplicate_parameter: 命名参数名称须唯一")
    values = resolve_parameter_expressions(definitions, {})
    for item in parameters:
        item.value = values[item.name].value / UNITS[item.unit].value
    return values
