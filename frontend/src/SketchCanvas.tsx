import { useEffect, useId, useRef, useState, type PointerEvent } from "react";
import { sketchSchema, type Sketch, type SketchEntity, type SketchSolveReport } from "./schema";
import { arcGeometry, entityHandles, entityPath, entityPoint, fitSketch, moveEntity, moveHandle, pointDistance, projectPointToLine,
  sketchPointAt, snapSketchPoint, type SketchHandle, type SketchPoint, type SketchView } from "./sketchGeometry";
import "./SketchCanvas.css";

type Tool = "select" | "point" | "line" | "polyline" | "rectangle" | "circle" | "arc" | "pan";
type Drag = { entityId: string; handle?: SketchHandle["key"]; start: SketchPoint; client: SketchPoint; entities: SketchEntity[] };
const tools: [Tool, string][] = [["select", "选择 / 拖动"], ["point", "画参考点"], ["line", "画直线"], ["polyline", "画折线"], ["rectangle", "画矩形"], ["circle", "画圆"], ["arc", "画圆弧"], ["pan", "平移"]];
const typeNames = { line: "直线", arc: "圆弧", circle: "圆", point: "参考点" };
const handleNames = { start: "起点", through: "经过点", end: "终点", center: "圆心", radius: "半径", position: "位置" };
const constraintNames: Record<string, string> = { fixed: "固定", fixed_point: "固定点", coincident: "重合", angle: "夹角", length: "长度", distance: "间距", horizontal_distance: "ΔX", vertical_distance: "ΔY", radius: "半径", orientation: "方向角", arc_angle: "圆弧角", horizontal: "水平", vertical: "竖直", parallel: "平行", perpendicular: "垂直", equal: "相等", tangent: "端点相切", midpoint: "中点", point_on_line: "点在线上", concentric: "同心", diameter: "直径", symmetry: "两锚点对称" };
const id = (prefix: string) => `${prefix}_${crypto.randomUUID().replaceAll("-", "")}`;
const line = (start: SketchPoint, end: SketchPoint, construction: boolean): SketchEntity => ({ entity_id: id("line"), type: "line", start, end, construction });

export default function SketchCanvas({ sketch, disabled, onChange, selectedEntityIds, onSelectEntities,
  selectedConstraintId, onSelectConstraint, solvedEntities, referenceDimensions }: {
  sketch: Sketch; disabled: boolean; onChange: (sketch: Sketch) => void;
  selectedEntityIds: string[]; onSelectEntities: (ids: string[]) => void;
  selectedConstraintId: string | null; onSelectConstraint: (id: string | null) => void;
  solvedEntities?: SketchEntity[];
  referenceDimensions?: SketchSolveReport["reference_dimensions"];
}) {
  const svg = useRef<SVGSVGElement>(null), patternId = useId().replaceAll(":", "");
  const [size, setSize] = useState({ width: 800, height: 360 });
  const [view, setView] = useState<SketchView>({ center: [0, 0], scale: 5 });
  const [tool, setTool] = useState<Tool>("select"), [points, setPoints] = useState<SketchPoint[]>([]);
  const [cursor, setCursor] = useState<{ point: SketchPoint; label: string } | null>(null);
  const [construction, setConstruction] = useState(false), [snap, setSnap] = useState(true), [grid, setGrid] = useState(1);
  const [message, setMessage] = useState(""), [previewEntities, setPreviewEntities] = useState<SketchEntity[] | null>(null);
  const drag = useRef<Drag | null>(null), pan = useRef<{ client: SketchPoint; center: SketchPoint } | null>(null);
  const polyline = useRef<{ first: SketchPoint; firstId: string; lastId: string } | null>(null);
  const cancel = () => { drag.current = null; pan.current = null; polyline.current = null; setPreviewEntities(null); setPoints([]); setCursor(null); };
  useEffect(() => {
    if (!svg.current) return;
    const host = svg.current;
    const observer = new ResizeObserver(() => setSize({ width: host.clientWidth, height: host.clientHeight }));
    observer.observe(host);
    return () => observer.disconnect();
  }, []);
  useEffect(() => { cancel(); setTool("select"); setMessage(""); setView(fitSketch(sketch.entities, size.width, size.height)); }, [sketch.sketch_id]);
  useEffect(() => { if (disabled) cancel(); }, [disabled]);
  useEffect(() => {
    const host = svg.current;
    if (!host) return;
    const onWheel = (event: WheelEvent) => { event.preventDefault(); zoom(event.deltaY < 0 ? 1.15 : 1 / 1.15, rawPoint(event)); };
    host.addEventListener("wheel", onWheel, { passive: false });
    return () => host.removeEventListener("wheel", onWheel);
  }, [view]);

  const commit = (entities: SketchEntity[], constraints = sketch.constraints) => {
    const next = { ...sketch, entities, constraints };
    // An empty drawing is an editable draft; the parent still rejects saving it.
    const parsed = entities.length ? sketchSchema.safeParse(next) : null;
    if (parsed && !parsed.success) { setMessage(parsed.error.issues[0]?.message ?? "草图输入无效"); return false; }
    if (entities.some((entity) => entity.type === "circle" && entity.radius <= 1e-6)) { setMessage("圆半径必须大于 0.000001 mm"); return false; }
    onChange(next); setMessage(""); return true;
  };
  const rawPoint = (event: { clientX: number; clientY: number }) => sketchPointAt([event.clientX, event.clientY], svg.current!.getBoundingClientRect(), view);
  const pointFor = (event: { clientX: number; clientY: number }) => {
    const raw = rawPoint(event);
    return snap ? snapSketchPoint(raw, sketch.entities.filter((entity) => entity.entity_id !== drag.current?.entityId), 9 / view.scale, grid) : { point: raw, label: "" };
  };
  const chooseTool = (next: Tool) => { cancel(); setTool(next); setMessage(""); svg.current?.focus(); };
  const selectEntity = (entityId: string, multiple: boolean) => {
    onSelectConstraint(null);
    onSelectEntities(multiple ? selectedEntityIds.includes(entityId) ? selectedEntityIds.filter((item) => item !== entityId) : [...selectedEntityIds, entityId] : [entityId]);
  };
  const startDrag = (event: PointerEvent, entity: SketchEntity, handle?: SketchHandle["key"]) => {
    if (tool !== "select" || event.button !== 0) return;
    event.stopPropagation(); svg.current?.focus();
    selectEntity(entity.entity_id, event.shiftKey);
    if (disabled || event.shiftKey) return;
    drag.current = { entityId: entity.entity_id, handle, start: rawPoint(event), client: [event.clientX, event.clientY], entities: sketch.entities };
    svg.current?.setPointerCapture(event.pointerId);
  };
  const removeSelected = () => {
    if (disabled) return;
    cancel();
    if (selectedConstraintId) {
      commit(sketch.entities, sketch.constraints.filter((constraint) => constraint.constraint_id !== selectedConstraintId)); onSelectConstraint(null); return;
    }
    const linked = sketch.constraints.filter((constraint) => constraint.entity_ids.some((entityId) => selectedEntityIds.includes(entityId)));
    if (linked.length && !window.confirm(`删除实体会同时移除 ${linked.length} 个引用它的约束。继续？`)) return;
    if (commit(sketch.entities.filter((entity) => !selectedEntityIds.includes(entity.entity_id)), sketch.constraints.filter((constraint) => !linked.includes(constraint)))) onSelectEntities([]);
  };
  const drawAt = (point: SketchPoint) => {
    if (disabled) return;
    if (tool === "point") {
      const added: SketchEntity = { entity_id: id("point"), type: "point", position: point, construction: true };
      if (commit([...sketch.entities, added])) { onSelectEntities([added.entity_id]); onSelectConstraint(null); }
      return;
    }
    if (!points.length) { setPoints([point]); return; }
    const start = points[0];
    if (pointDistance(start, point) < 1e-6) { setMessage("请选择不同的点"); return; }
    if (tool === "arc" && points.length === 1) { setPoints([start, point]); return; }
    let added: SketchEntity[];
    const constraints = [...sketch.constraints];
    const join = (first: string, second: string) => constraints.push({ constraint_id: id("constraint"), kind: "coincident", entity_ids: [first, second], value: null, positions: null, driving: true });
    if (tool === "circle") added = [{ entity_id: id("circle"), type: "circle", center: start, radius: pointDistance(start, point), construction }];
    else if (tool === "arc") added = [{ entity_id: id("arc"), type: "arc", start, through: points[1], end: point, construction }];
    else if (tool === "rectangle") {
      if (Math.abs(start[0] - point[0]) < 1e-6 || Math.abs(start[1] - point[1]) < 1e-6) { setMessage("矩形的宽和高都必须大于零"); return; }
      const corners: SketchPoint[] = [start, [point[0], start[1]], point, [start[0], point[1]]];
      added = corners.map((corner, index) => line(corner, corners[(index + 1) % 4], construction));
      added.forEach((entity, index) => {
        join(entity.entity_id, added[(index + 1) % 4].entity_id);
        constraints.push({ constraint_id: id("constraint"), kind: index % 2 ? "vertical" : "horizontal", entity_ids: [entity.entity_id], value: null, positions: null, driving: true });
      });
    } else {
      added = [line(start, point, construction)];
      if (tool === "polyline" && polyline.current) join(polyline.current.lastId, added[0].entity_id);
    }
    const closes = tool === "polyline" && polyline.current && pointDistance(polyline.current.first, point) < 1e-6;
    if (closes && polyline.current) join(added[0].entity_id, polyline.current.firstId);
    if (!commit([...sketch.entities, ...added], constraints)) return;
    onSelectEntities(added.map((entity) => entity.entity_id)); onSelectConstraint(null);
    if (tool === "polyline" && !closes) {
      polyline.current = { first: polyline.current?.first ?? start, firstId: polyline.current?.firstId ?? added[0].entity_id, lastId: added[0].entity_id }; setPoints([point]);
    } else { setPoints([]); polyline.current = null; }
  };
  const onPointerDown = (event: PointerEvent<SVGSVGElement>) => {
    if (event.button !== 0 && event.button !== 1) return;
    event.preventDefault(); svg.current?.focus();
    if (tool === "pan" || event.button === 1) {
      pan.current = { client: [event.clientX, event.clientY], center: view.center }; event.currentTarget.setPointerCapture(event.pointerId); return;
    }
    if (tool === "select") { onSelectEntities([]); onSelectConstraint(null); return; }
    drawAt(pointFor(event).point);
  };
  const onPointerMove = (event: PointerEvent<SVGSVGElement>) => {
    if (pan.current) {
      setView({ ...view, center: [pan.current.center[0] - (event.clientX - pan.current.client[0]) / view.scale, pan.current.center[1] + (event.clientY - pan.current.client[1]) / view.scale] }); return;
    }
    const next = pointFor(event); setCursor(next);
    const current = drag.current;
    if (!current || disabled) return;
    const delta: SketchPoint = [next.point[0] - current.start[0], next.point[1] - current.start[1]];
    setPreviewEntities(current.entities.map((entity) => entity.entity_id !== current.entityId ? entity
      : current.handle ? moveHandle(entity, current.handle, next.point) : moveEntity(entity, delta)));
  };
  const endDrag = (event: PointerEvent<SVGSVGElement>) => {
    if (drag.current && !disabled && previewEntities && pointDistance(drag.current.client, [event.clientX, event.clientY]) > 2) commit(previewEntities);
    drag.current = null; pan.current = null; setPreviewEntities(null);
    if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId);
  };
  const zoom = (factor: number, at: SketchPoint = view.center) => setView((current) => {
    const scale = Math.min(200, Math.max(0.005, current.scale * factor));
    return { scale, center: [at[0] - (at[0] - current.center[0]) * current.scale / scale, at[1] - (at[1] - current.center[1]) * current.scale / scale] };
  });
  const entities = previewEntities ?? sketch.entities, pixel = 1 / view.scale;
  const left = view.center[0] - size.width * pixel / 2, top = -view.center[1] - size.height * pixel / 2;
  const gridDisplay = grid * view.scale >= 8 ? grid : grid * 10 ** Math.ceil(Math.log10(8 / (grid * view.scale)));
  let ghost: SketchEntity[] = [];
  if (points.length && cursor) {
    const point = cursor.point, start = points[0];
    if (tool === "circle") ghost = [{ entity_id: "preview", type: "circle", center: start, radius: pointDistance(start, point), construction }];
    else if (tool === "arc" && points.length === 2) ghost = [{ entity_id: "preview", type: "arc", start, through: points[1], end: point, construction }];
    else if (tool === "rectangle") {
      const corners: SketchPoint[] = [start, [point[0], start[1]], point, [start[0], point[1]]];
      ghost = corners.map((corner, index) => ({ entity_id: `preview${index}`, type: "line", start: corner, end: corners[(index + 1) % 4], construction }));
    } else ghost = [{ entity_id: "preview", type: "line", start, end: point, construction }];
  }
  const instructions = tool === "select" ? "点击选择，Shift 多选；拖动实体或控制点编辑。Delete 删除。"
    : tool === "point" ? "单击添加参考点；参考点不生成轮廓，可参与固定、重合和间距约束。"
    : tool === "pan" ? "拖动画布平移；滚轮缩放。" : tool === "arc" ? "依次点击起点、经过点、终点；Esc 取消当前绘制。"
      : tool === "polyline" ? "连续点击顶点，点击首点闭合；Enter 结束折线，Esc 取消未完成线段。"
        : tool === "circle" ? "点击圆心，再点击圆周；Esc 取消。" : tool === "rectangle" ? "点击两个对角点，自动添加重合和水平/竖直约束。" : "点击起点和终点；Esc 取消。";
  const separateLabels = sketch.constraints.some((constraint) => constraint.driving === false);
  const occupiedLabels: { x: number; y: number; width: number }[] = [];
  return <section className="sketch-canvas-panel" aria-label="交互式草图视口">
    <div className="sketch-canvas-toolbar" role="toolbar" aria-label="草图绘图工具">
      {tools.map(([value, label]) => <button type="button" key={value} aria-pressed={tool === value} disabled={disabled && value !== "select" && value !== "pan"} onClick={() => chooseTool(value)}>{label}</button>)}
      <button type="button" disabled={disabled || (!selectedEntityIds.length && !selectedConstraintId)} onClick={removeSelected}>删除选中</button>
      <button type="button" disabled={disabled || !sketch.entities.some((entity) => selectedEntityIds.includes(entity.entity_id) && entity.type !== "point")} onClick={() => commit(sketch.entities.map((entity) => selectedEntityIds.includes(entity.entity_id) && entity.type !== "point" ? { ...entity, construction: !entity.construction } : entity))}>切换构造几何</button>
    </div>
    <div className="sketch-canvas-options">
      <label><input type="checkbox" checked={snap} onChange={(event) => setSnap(event.target.checked)} />捕捉</label>
      <label>网格 mm<input aria-label="草图网格间距" type="number" min="0.01" max="1000" step="any" value={grid} onChange={(event) => { const value = event.currentTarget.valueAsNumber; if (Number.isFinite(value) && value >= 0.01 && value <= 1000) setGrid(value); }} /></label>
      <label><input type="checkbox" checked={tool === "point" || construction} disabled={disabled || tool === "point"} onChange={(event) => setConstruction(event.target.checked)} />绘制构造几何</label>
      <div className="sketch-canvas-zoom"><button type="button" aria-label="缩小草图" onClick={() => zoom(0.8)}>−</button><button type="button" aria-label="放大草图" onClick={() => zoom(1.25)}>＋</button><button type="button" onClick={() => setView(fitSketch(entities, size.width, size.height))}>适合草图</button></div>
    </div>
    <svg ref={svg} className={`sketch-canvas tool-${tool}`} role="application" aria-label="草图画布" tabIndex={0}
      viewBox={`${left} ${top} ${size.width * pixel} ${size.height * pixel}`} preserveAspectRatio="none"
      data-center-x={view.center[0]} data-center-y={view.center[1]} data-scale={view.scale}
      onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={endDrag}
      onPointerCancel={() => { drag.current = null; pan.current = null; setPreviewEntities(null); }}
      onKeyDown={(event) => {
        if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); cancel(); setTool("select"); }
        if (event.key === "Enter" && tool === "polyline") { event.preventDefault(); cancel(); }
        if (event.key === "Delete" || event.key === "Backspace") { event.preventDefault(); removeSelected(); }
      }}>
      <defs><pattern id={patternId} width={gridDisplay} height={gridDisplay} patternUnits="userSpaceOnUse"><path d={`M ${gridDisplay} 0 H 0 V ${gridDisplay}`} fill="none" stroke="#dfe7ed" strokeWidth={pixel} /></pattern></defs>
      <rect x={left} y={top} width={size.width * pixel} height={size.height * pixel} fill={`url(#${patternId})`} />
      <path d={`M ${left} 0 H ${left + size.width * pixel} M 0 ${top} V ${top + size.height * pixel}`} stroke="#a7b8c5" strokeWidth={pixel} />
      <text x={left + (size.width - 24) * pixel} y={-4 * pixel} fontSize={11 * pixel} fill="#718899">u</text>
      <text x={4 * pixel} y={top + 15 * pixel} fontSize={11 * pixel} fill="#718899">v</text>
      {(solvedEntities ?? []).map((entity) => entity.type === "point"
        ? <circle key={`solved-${entity.entity_id}`} cx={entity.position[0]} cy={-entity.position[1]} r={5 * pixel} className="sketch-solved-path" strokeWidth={2 * pixel} />
        : <path key={`solved-${entity.entity_id}`} d={entityPath(entity)} className="sketch-solved-path" strokeWidth={2 * pixel} strokeDasharray={`${5 * pixel} ${3 * pixel}`} />)}
      {entities.map((entity, index) => {
        const selected = selectedEntityIds.includes(entity.entity_id), label = `草图实体 ${index + 1} ${typeNames[entity.type]}`;
        return <g key={entity.entity_id}>
          {entity.type === "point" ? <>
            <circle cx={entity.position[0]} cy={-entity.position[1]} r={3.5 * pixel} className={`sketch-reference-point${selected ? " selected" : ""}`} strokeWidth={1.5 * pixel} />
            <circle cx={entity.position[0]} cy={-entity.position[1]} r={8 * pixel} className="sketch-point-hit" role="button" tabIndex={tool === "select" ? 0 : -1} aria-label={label} aria-pressed={selected}
              onPointerDown={(event) => startDrag(event, entity)} onKeyDown={(event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); selectEntity(entity.entity_id, event.shiftKey); } }}><title>{label}</title></circle>
          </> : <>
            <path d={entityPath(entity)} className={`sketch-entity-path${selected ? " selected" : ""}${entity.construction ? " construction" : ""}`} strokeWidth={(selected ? 2.5 : 1.8) * pixel} strokeDasharray={entity.construction ? `${6 * pixel} ${4 * pixel}` : undefined} />
            <path d={entityPath(entity)} className="sketch-entity-hit" strokeWidth={12 * pixel} role="button" tabIndex={tool === "select" ? 0 : -1} aria-label={label} aria-pressed={selected}
              onPointerDown={(event) => startDrag(event, entity)} onKeyDown={(event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); selectEntity(entity.entity_id, event.shiftKey); } }}><title>{label}</title></path>
          </>}
          {selected && entityHandles(entity).filter((handle) => handle.point.every(Number.isFinite)).map((handle) => <circle key={handle.key} cx={handle.point[0]} cy={-handle.point[1]} r={4.5 * pixel} className="sketch-handle" strokeWidth={1.5 * pixel}
            aria-label={`拖动实体 ${index + 1} ${handleNames[handle.key]}`} onPointerDown={(event) => startDrag(event, entity, handle.key)} />)}
        </g>;
      })}
      {sketch.constraints.map((constraint, index) => {
        const reference = constraint.driving === false;
        const measurement = reference && solvedEntities ? referenceDimensions?.find((item) => item.constraint_id === constraint.constraint_id && item.kind === constraint.kind) : undefined;
        const referenced = constraint.kind === "symmetry" || measurement ? solvedEntities ?? entities : entities;
        const first = referenced.find((entity) => entity.entity_id === constraint.entity_ids[0]);
        const second = referenced.find((entity) => entity.entity_id === constraint.entity_ids[1]);
        if (!first) return null;
        let from = entityPoint(first), to: SketchPoint | null = second ? entityPoint(second) : null;
        let extension: [SketchPoint, SketchPoint] | null = null;
        let symmetryCenter: SketchPoint | null = null, symmetryAxis: [SketchPoint, SketchPoint] | null = null;
        if (constraint.kind === "symmetry") {
          const basis = referenced.find((entity) => entity.entity_id === constraint.entity_ids[2]);
          if (!second || !basis || (basis.type !== "point" && basis.type !== "line")) return null;
          from = first.type === "circle" ? first.center : entityPoint(first, constraint.positions?.[0] ?? 1);
          to = second.type === "circle" ? second.center : entityPoint(second, constraint.positions?.[1] ?? 0);
          if (basis.type === "point") symmetryCenter = basis.position;
          else {
            const dx = basis.end[0] - basis.start[0], dy = basis.end[1] - basis.start[1], length = Math.hypot(dx, dy);
            if (length <= 1e-9) return null;
            const midpoint: SketchPoint = [(from[0] + to[0]) / 2, (from[1] + to[1]) / 2];
            const center = projectPointToLine(basis, midpoint)?.point;
            if (!center) return null;
            const reach = Math.hypot(size.width, size.height) * pixel / length;
            symmetryAxis = [[center[0] - reach * dx, center[1] - reach * dy], [center[0] + reach * dx, center[1] + reach * dy]];
          }
        }
        if (constraint.kind === "length" && first.type === "line") { from = first.start; to = first.end; }
        if (constraint.kind === "radius" || constraint.kind === "diameter") {
          const center = first.type === "circle" ? first.center : first.type === "arc" ? arcGeometry(first)?.center : undefined;
          if (center) {
            to = entityPoint(first, 0.25);
            from = constraint.kind === "diameter" ? [2 * center[0] - to[0], 2 * center[1] - to[1]] : center;
          }
        }
        if (constraint.kind === "concentric" && second) {
          const center = (entity: SketchEntity) => entity.type === "circle" ? entity.center : entity.type === "arc" ? arcGeometry(entity)?.center : undefined;
          const firstCenter = center(first), secondCenter = center(second);
          if (firstCenter && secondCenter) { from = firstCenter; to = secondCenter; }
        }
        const axisDistance = constraint.kind === "horizontal_distance" || constraint.kind === "vertical_distance";
        if ((constraint.kind === "distance" || axisDistance) && second) { from = entityPoint(first, constraint.positions?.[0] ?? 1); to = entityPoint(second, constraint.positions?.[1] ?? 0); }
        if (constraint.kind === "tangent" && second) { from = entityPoint(first, 1); to = entityPoint(second, 0); }
        if (constraint.kind === "point_on_line" && second) {
          const point = first.type === "point" ? first : second.type === "point" ? second : null;
          const line = first.type === "line" ? first : second.type === "line" ? second : null;
          const projection = point && line ? projectPointToLine(line, point.position) : null;
          if (point && line && projection) {
            from = point.position; to = projection.point;
            if (projection.parameter < 0 || projection.parameter > 1)
              extension = [projection.parameter < 0 ? line.start : line.end, projection.point];
          }
        }
        if (!from.every(Number.isFinite) || (to && !to.every(Number.isFinite))) return null;
        let dimensionFrom = from, dimensionTo = reference && !measurement ? null : to;
        if (axisDistance && to && (!reference || measurement)) {
          const offset = (24 + index % 3 * 17) * pixel;
          if (constraint.kind === "horizontal_distance") {
            const y = Math.max(from[1], to[1]) + offset;
            dimensionFrom = [from[0], y]; dimensionTo = [to[0], y];
          } else {
            const x = Math.max(from[0], to[0]) + offset;
            dimensionFrom = [x, from[1]]; dimensionTo = [x, to[1]];
          }
        }
        const anchor = symmetryCenter ?? (dimensionTo ? [(dimensionFrom[0] + dimensionTo[0]) / 2, (dimensionFrom[1] + dimensionTo[1]) / 2] : dimensionFrom);
        const numeric = reference ? measurement?.value : constraint.value;
        const value = numeric === undefined ? " 未求解" : numeric === null ? "" : !Number.isFinite(numeric) ? " 待输入" : ` ${constraint.kind === "diameter" ? "Ø" : axisDistance && numeric > 0 ? "+" : ""}${Number(numeric.toPrecision(6))}${["angle", "orientation", "arc_angle"].includes(constraint.kind) ? "°" : constraint.kind === "fixed_point" ? "" : " mm"}`;
        const text = `${reference ? "REF " : ""}${constraintNames[constraint.kind] ?? constraint.kind}${value}`, width = (text.length * (constraint.kind === "symmetry" || reference ? 11 : 8) + 12) * pixel;
        const labelX = anchor[0] + 10 * pixel, labelY = -anchor[1] - (14 + index % 3 * 17) * pixel;
        const boundedLabel = separateLabels || axisDistance || constraint.kind === "symmetry";
        const x = boundedLabel ? Math.min(Math.max(labelX, left + 4 * pixel), left + size.width * pixel - width + 4 * pixel) : labelX;
        let y = boundedLabel ? Math.min(Math.max(labelY, top + 14 * pixel), top + (size.height - 5) * pixel) : labelY;
        if (separateLabels) {
          const candidates = Array.from({ length: Math.ceil(size.height / 21) }, (_, step) => [y + step * 21 * pixel, y - step * 21 * pixel]).flat();
          // shortcut: retain the original label when viewport rows are exhausted; add columns if dense sketches require them.
          y = candidates.find((candidate) => candidate >= top + 14 * pixel && candidate <= top + (size.height - 5) * pixel
            && occupiedLabels.every((other) => x + width + 3 * pixel <= other.x || other.x + other.width + 3 * pixel <= x
              || candidate + 20 * pixel <= other.y || other.y + 20 * pixel <= candidate)) ?? y;
        }
        occupiedLabels.push({ x, y, width });
        return <g key={constraint.constraint_id} className={`sketch-annotation${selectedConstraintId === constraint.constraint_id ? " selected" : ""}`}>
          {constraint.kind === "symmetry" && to && <>
            {[from, to].map((point, slot) => <circle key={slot} cx={point[0]} cy={-point[1]} r={3 * pixel} className="sketch-symmetry-anchor" strokeWidth={pixel} />)}
            {symmetryCenter && <circle cx={symmetryCenter[0]} cy={-symmetryCenter[1]} r={5 * pixel} className="sketch-symmetry-center" strokeWidth={pixel} />}
            {symmetryAxis && <path className="sketch-line-extension sketch-symmetry-axis" d={`M ${symmetryAxis[0][0]} ${-symmetryAxis[0][1]} L ${symmetryAxis[1][0]} ${-symmetryAxis[1][1]}`}
              strokeWidth={pixel} strokeDasharray={`${4 * pixel} ${3 * pixel}`} pointerEvents="none" />}
          </>}
          {extension && <path className="sketch-line-extension" d={`M ${extension[0][0]} ${-extension[0][1]} L ${extension[1][0]} ${-extension[1][1]}`}
            strokeWidth={pixel} strokeDasharray={`${4 * pixel} ${3 * pixel}`} pointerEvents="none" />}
          {axisDistance && to && dimensionTo && <path className="sketch-axis-extension" d={`M ${from[0]} ${-from[1]} L ${dimensionFrom[0]} ${-dimensionFrom[1]} M ${to[0]} ${-to[1]} L ${dimensionTo[0]} ${-dimensionTo[1]}`} strokeWidth={pixel} />}
          {dimensionTo && <path data-dimension-axis={axisDistance ? constraint.kind === "horizontal_distance" ? "x" : "y" : undefined}
            d={`M ${dimensionFrom[0]} ${-dimensionFrom[1]} L ${dimensionTo[0]} ${-dimensionTo[1]}`} strokeWidth={pixel} />}
          <path d={`M ${anchor[0]} ${-anchor[1]} L ${x} ${y}`} strokeWidth={pixel} />
          <g role="button" tabIndex={0} aria-label={`草图标注 ${index + 1} ${text}`} aria-pressed={selectedConstraintId === constraint.constraint_id} className={`sketch-dimension${selectedConstraintId === constraint.constraint_id ? " selected" : ""}`}
            onPointerDown={(event) => { if (tool !== "select" || event.button !== 0) return; event.preventDefault(); event.stopPropagation(); onSelectConstraint(constraint.constraint_id); onSelectEntities(constraint.entity_ids); }}
            onKeyDown={(event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); onSelectConstraint(constraint.constraint_id); onSelectEntities(constraint.entity_ids); } }}>
            <rect x={x - 4 * pixel} y={y - 12 * pixel} width={width} height={17 * pixel} rx={2 * pixel} strokeWidth={pixel} />
            <text x={x} y={y} fontSize={11 * pixel}>{text}</text><title>{`点击编辑${constraintNames[constraint.kind] ?? constraint.kind}约束`}</title>
          </g>
        </g>;
      })}
      {ghost.map((entity) => <path key={entity.entity_id} d={entityPath(entity)} className="sketch-ghost-path" strokeWidth={1.5 * pixel} strokeDasharray={`${5 * pixel} ${3 * pixel}`} />)}
      {points.map((point, index) => <circle key={index} cx={point[0]} cy={-point[1]} r={3 * pixel} fill="#d38442" />)}
      {cursor && (tool !== "select" && tool !== "pan" || !!drag.current) && <g pointerEvents="none"><path d={`M ${cursor.point[0] - 6 * pixel} ${-cursor.point[1]} h ${12 * pixel} M ${cursor.point[0]} ${-cursor.point[1] - 6 * pixel} v ${12 * pixel}`} stroke="#bc713c" strokeWidth={pixel} />{cursor.label && <text x={cursor.point[0] + 10 * pixel} y={-cursor.point[1] + 16 * pixel} fontSize={11 * pixel} fill="#945c30">{cursor.label}</text>}</g>}
    </svg>
    <div className="sketch-canvas-status"><span>{sketch.datum_id ? "局部基准" : sketch.plane} · u/v（mm） · {entities.length}/64 实体</span><span>{cursor ? `u ${cursor.point[0].toFixed(3)} · v ${cursor.point[1].toFixed(3)}${cursor.label ? ` · ${cursor.label}` : ""}` : "滚轮缩放 · 中键平移"}</span></div>
    <p className="sketch-canvas-help">{instructions} {solvedEntities && "绿色虚线为本次实际求解结果。"}</p>
    <p className="sketch-canvas-help">端点、圆心及网格捕捉只定位；折线和矩形自动添加连接约束，其余连接可添加重合约束。</p>
    {message && <p className="sketch-canvas-error" role="alert">{message}</p>}
  </section>;
}
