export type ArcPoint = [number, number];
export type ArcSupport = { center_mm: ArcPoint; radius_mm: number };
type Rational = [bigint, bigint];
const tau = 2 * Math.PI;
const abs = (value: bigint) => value < 0n ? -value : value;
function rational(numerator: bigint, denominator = 1n): Rational {
  if (denominator < 0n) { numerator = -numerator; denominator = -denominator; }
  let a = abs(numerator), b = denominator;
  while (b) [a, b] = [b, a % b];
  return [numerator / a, denominator / a];
}
const add = (a: Rational, b: Rational) => rational(a[0] * b[1] + b[0] * a[1], a[1] * b[1]);
const subtract = (a: Rational, b: Rational) => rational(a[0] * b[1] - b[0] * a[1], a[1] * b[1]);
const multiply = (a: Rational, b: Rational) => rational(a[0] * b[0], a[1] * b[1]);
const divide = (a: Rational, b: Rational) => rational(a[0] * b[1], a[1] * b[0]);
const squared = (value: Rational): Rational => [value[0] * value[0], value[1] * value[1]];
const compare = (a: Rational, b: Rational) => a[0] * b[1] - b[0] * a[1];
const power2 = (exponent: number): Rational => exponent < 0 ? [1n, 1n << BigInt(-exponent)] : [1n << BigInt(exponent), 1n];
const budget: Rational = [1n, 1_000_000_000n];

function exact(value: number): Rational {
  const bytes = new DataView(new ArrayBuffer(8));
  bytes.setFloat64(0, value);
  const bits = bytes.getBigUint64(0), exponent = Number((bits >> 52n) & 2047n);
  const significand = (bits & ((1n << 52n) - 1n)) | (exponent ? 1n << 52n : 0n);
  if (!significand) return [0n, 1n];
  return multiply([bits >> 63n ? -significand : significand, 1n], power2(exponent ? exponent - 1075 : -1074));
}

function nearestEven(value: Rational) {
  const numerator = abs(value[0]), quotient = numerator / value[1], remainder = numerator % value[1];
  const rounded = quotient + (2n * remainder > value[1] || 2n * remainder === value[1] && quotient % 2n !== 0n ? 1n : 0n);
  return value[0] < 0n ? -rounded : rounded;
}

function integerSqrt(value: bigint) {
  if (value < 2n) return value;
  let result = 1n << BigInt(Math.ceil(value.toString(2).length / 2));
  for (;;) {
    const next = (result + value / result) / 2n;
    if (next >= result) return result;
    result = next;
  }
}

function sqrtNearestEven(value: Rational) {
  const floor = integerSqrt(value[0] / value[1]);
  const comparison = 4n * value[0] - value[1] * (2n * floor + 1n) ** 2n;
  return floor + (comparison > 0n || comparison === 0n && floor % 2n !== 0n ? 1n : 0n);
}

function dyadicNumber(index: bigint, exponent: number) {
  const shift = Math.max(0, abs(index).toString(2).length - 53);
  const rounded = shift ? nearestEven([index, 1n << BigInt(shift)]) : index;
  return Number(rounded) * 2 ** (exponent + shift) || 0;
}

function pointsValid(points: ArcPoint[]) {
  return points.every((point) => Array.isArray(point) && point.length === 2
    && point.every((value) => Number.isFinite(value) && Math.abs(value) <= 10000))
    && new Set(points.map((point) => point.join(","))).size === 3;
}
function supportValid(support: ArcSupport) {
  return support && Array.isArray(support.center_mm) && support.center_mm.length === 2
    && support.center_mm.every(Number.isFinite) && Number.isFinite(support.radius_mm) && support.radius_mm > 0;
}
function triangle(points: ArcPoint[]) {
  const [a, b, c] = points.map((point) => point.map(exact));
  const bx = subtract(b[0], a[0]), by = subtract(b[1], a[1]);
  const cx = subtract(c[0], a[0]), cy = subtract(c[1], a[1]);
  return { a, b, c, bx, by, cx, cy, area: subtract(multiply(bx, cy), multiply(by, cx)) };
}
const distanceSquared = (a: Rational[], b: Rational[]) => add(squared(subtract(a[0], b[0])), squared(subtract(a[1], b[1])));

export function arcParameters(start: ArcPoint, through: ArcPoint, end: ArcPoint, support: ArcSupport) {
  if (!supportValid(support) || [start, through, end].some((point) => !Array.isArray(point) || point.length !== 2 || !point.every(Number.isFinite))) return null;
  const center = support.center_mm, radius = support.radius_mm;
  const angles = [start, through, end].map((point) => Math.atan2(point[1] - center[1], point[0] - center[0]));
  const positive = (angle: number) => { const remainder = angle % tau; return remainder < 0 ? remainder + tau : remainder; };
  const last = positive(angles[2] - angles[0]), middle = positive(angles[1] - angles[0]);
  if (!Number.isFinite(last) || !Number.isFinite(middle) || last === 0 || middle === 0 || middle === last) return null;
  return { center, radius, start: angles[0], sweep: middle <= last ? last : last - tau };
}

export function validateArcSupport(start: ArcPoint, through: ArcPoint, end: ArcPoint, support: ArcSupport): boolean {
  const points = [start, through, end];
  if (!pointsValid(points) || !supportValid(support)) return false;
  const { area } = triangle(points);
  if (compare([abs(area[0]), area[1]], budget) <= 0) return false;
  const center = support.center_mm.map(exact), radius = exact(support.radius_mm);
  const lower = compare(radius, budget) > 0 ? squared(subtract(radius, budget)) : [0n, 1n] as Rational;
  const upper = squared(add(radius, budget));
  return points.every((point) => {
    const distance = distanceSquared(point.map(exact), center);
    return compare(distance, lower) >= 0 && compare(distance, upper) <= 0;
  }) && arcParameters(start, through, end, support) !== null;
}

export function createArcSupport(start: ArcPoint, through: ArcPoint, end: ArcPoint): ArcSupport | null {
  const points = [start, through, end];
  if (!pointsValid(points)) return null;
  const { a, b, c, bx, by, cx, cy, area } = triangle(points);
  if (compare([abs(area[0]), area[1]], budget) <= 0) return null;
  const denominator = multiply([2n, 1n], area), b2 = add(squared(bx), squared(by)), c2 = add(squared(cx), squared(cy));
  const center = [add(a[0], divide(subtract(multiply(cy, b2), multiply(by, c2)), denominator)),
    add(a[1], divide(subtract(multiply(bx, c2), multiply(cx, b2)), denominator))];
  const radiusSquared = distanceSquared(a, center);
  let longest: Rational = [1n, 1n];
  for (const distance of [distanceSquared(a, b), distanceSquared(b, c), distanceSquared(c, a)])
    if (compare(distance, longest) > 0) longest = distance;
  let exponent = 0;
  while (compare(power2(2 * exponent), longest) < 0) exponent++;
  const quantum = power2(exponent - 50);
  const values = [...center.map((value) => dyadicNumber(nearestEven(divide(value, quantum)), exponent - 50)),
    dyadicNumber(sqrtNearestEven(divide(radiusSquared, squared(quantum))), exponent - 50)];
  const support: ArcSupport = { center_mm: [values[0], values[1]], radius_mm: values[2] };
  if (!supportValid(support)) return null;
  const displacement = distanceSquared(support.center_mm.map(exact), center), radius = exact(support.radius_mm);
  const halfBudget = divide(budget, [2n, 1n]);
  // The exact coefficient gates bound the entire finite arc by 4*centerShift + radiusShift <= 1e-9 mm.
  if (compare(displacement, squared(divide(budget, [8n, 1n]))) > 0 || compare(radius, halfBudget) <= 0
    || compare(radiusSquared, squared(subtract(radius, halfBudget))) < 0 || compare(radiusSquared, squared(add(radius, halfBudget))) > 0
    || compare(displacement, divide(radiusSquared, [4n, 1n])) > 0
    || compare(radiusSquared, squared(multiply(radius, [2n, 3n]))) < 0 || compare(radiusSquared, squared(multiply(radius, [2n, 1n]))) > 0) return null;
  const geometry = arcParameters(start, through, end, support);
  return geometry && Math.abs(geometry.sweep) > 1e-9 && Math.abs(geometry.sweep) < tau - 1e-9 ? support : null;
}
