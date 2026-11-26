import {
  lazy,
  Fragment,
  Suspense,
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type FormEvent,
  type KeyboardEvent as ReactKeyboardEvent,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
} from "react";
import {
  Box,
  Boxes,
  ChevronDown,
  ChevronRight,
  CircleCheck,
  CircleHelp,
  CircleX,
  FileText,
  Download,
  Eye,
  EyeOff,
  FileJson,
  FolderOpen,
  GitBranch,
  History,
  Layers3,
  LoaderCircle,
  LogOut,
  Maximize,
  MessageSquare,
  Plus,
  Ruler,
  RotateCcw,
  ScanLine,
  Save,
  Send,
  Settings2,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Terminal,
  Undo2,
  Redo2,
  Trash2,
  Upload,
  Move3D,
  TriangleAlert,
  UserPlus,
  Users,
  X,
} from "lucide-react";
import { z } from "zod";
import type { TopologySelection, ViewOptions } from "./Viewport";
import { useDesign } from "./store";
import { currentHistorySources, stagedFeatureOrder, stagedFeatureSuppression, stagedRollbackPosition, type PendingChange } from "./draftHistory";
import { bindingKey, dimensionReference, insertDimensionReference, namedParameterUnits, parameterTargets } from "./namedParameters";
import { loadMaterialCatalog, loadProcessCatalog, previewSketch, request } from "./api";
import SketchCanvas from "./SketchCanvas";
import { arcGeometry, authorSketchArc, entityPoint, resizeCircularSketchPattern, resizeLinearSketchPattern, resizeRectangularSketchPattern } from "./sketchGeometry";
import { sheetMetalBendDataSchema, type MaterialSnapshot, type ProcessCatalogEntry } from "./materials";
import { compareProjects, type Difference } from "./compare";
import { faceFrameInDefinition, modelProjectionSelection, modelSectionSelection, modelEllipseSectionSelection, modelLineSectionSelection, type LineSectionSelection, quaternionForNormal, vertexPointInDefinition, derivedPointInDefinition } from "./topology";
import {
  configSchema,
  namedParameterArgumentsSchema,
  type NamedParameter,
  type ParameterBinding,
  parseProject,
  sketchSchema,
  sketchProjectionDraftSchema,
  isProjectedEntity,
  isModelDerivedConstraint,
  projectionGeometryUnchanged,
  removeSketchEntities,
  projectionLockedMessage,
  referenceDimensionKinds,
  type Feature,
  type Sketch,
  type SketchEntity,
  type SketchPreview,
  type SketchProjectionRequest,
  type SketchSectionRequest,
  type Check,
  type Candidate,
  type Datum,
  type Joint,
  type AssemblyMate,
  type MateSolveReport,
  type SpringDamper,
  type PartDefinition,
  type PartInstance,
  type Pose,
  type StaticAnalysisRequest,
  type DrawingAnnotation,
  type Project,
  type ProjectManagementSummary,
  projectManagementSummarySchema,
  fdmPrintSettingsSchema,
} from "./schema";
import {
  fields,
  defaults,
  featureNames,
  type ParameterField,
} from "./parameters";
type SketchConstraint = Sketch["constraints"][number];
type SketchConstraintKind = SketchConstraint["kind"];
const sketchConstraintNames: Record<SketchConstraintKind, string> = {
  fixed: "固定", fixed_point: "固定点", coincident: "重合", angle: "夹角",
  length: "长度", distance: "间距", horizontal_distance: "水平距离 ΔX", vertical_distance: "竖直距离 ΔY", radius: "半径", orientation: "方向角", arc_angle: "圆弧角",
  horizontal: "水平", vertical: "竖直", parallel: "平行", perpendicular: "垂直", equal: "等长 / 等半径",
  tangent: "相切", midpoint: "中点", point_on_line: "点在线上", concentric: "同心", diameter: "直径", symmetry: "两锚点对称", offset: "偏移", linear_pattern: "线性阵列", circular_pattern: "圆周阵列", rectangular_pattern: "矩形阵列", model_projection: "模型投影", model_section: "模型交线",
};
const twoEntityConstraints = new Set<SketchConstraintKind>(["coincident", "angle", "distance", "horizontal_distance", "vertical_distance", "parallel", "perpendicular", "equal", "tangent", "midpoint", "point_on_line", "concentric", "offset"]);
const distanceConstraints = new Set<SketchConstraintKind>(["distance", "horizontal_distance", "vertical_distance"]);
const constraintEntityCount = (kind: SketchConstraintKind) => kind === "symmetry" ? 3 : twoEntityConstraints.has(kind) ? 2 : 1;
const pointCurveConstraints = new Set<SketchConstraintKind>(["midpoint", "point_on_line"]);
const valueConstraints = new Set<SketchConstraintKind>([
  "fixed_point", "angle", "length", "distance", "horizontal_distance", "vertical_distance", "radius", "diameter", "orientation", "arc_angle", "offset",
]);
const referenceConstraints = new Set<SketchConstraintKind>(referenceDimensionKinds);
function constraintEntityTypes(kind: SketchConstraintKind, slot = 0): SketchEntity["type"][] {
  if (kind === "symmetry") return slot === 2 ? ["point", "line"] : ["point", "line", "arc", "circle"];
  if (kind === "fixed") return ["line", "arc", "circle", "ellipse", "spline", "point"];
  if (kind === "coincident" || distanceConstraints.has(kind)) return ["line", "arc", "point"];
  if (kind === "midpoint") return ["point", "line", "arc"];
  if (kind === "point_on_line") return ["point", "line"];
  if (kind === "tangent") return ["line", "arc", "circle"];
  if (["fixed_point", "angle"].includes(kind)) return ["line", "arc"];
  if (["orientation", "horizontal", "vertical", "parallel", "perpendicular"].includes(kind)) return ["line"];
  if (kind === "arc_angle") return ["arc"];
  if (["radius", "diameter", "concentric"].includes(kind)) return ["arc", "circle"];
  return ["line", "arc", "circle"];
}
function tangentPairSupported(types: SketchEntity["type"][]) {
  return types.length === 2 && (types.includes("circle")
    ? types.every((type) => type === "circle" || type === "arc")
    : types.every((type) => type === "line" || type === "arc") && types.includes("arc"));
}
function hasTangentPair(entities: SketchEntity[]) {
  return entities.some((first, index) => entities.slice(index + 1).some((second) => tangentPairSupported([first.type, second.type])));
}
function makeSketch(): Sketch {
  const id = crypto.randomUUID().replaceAll("-", ""), timestamp = new Date().toISOString();
  return {
    sketch_id: `sketch_${id}`, name: "新草图", plane: "XY", origin: [0, 0, 0],
    datum_definition_id: null, datum_id: null,
    entities: [],
    constraints: [], created_at: timestamp, modified_at: timestamp,
  };
}
function moveSketchPoint(entity: SketchEntity, key: "start" | "through" | "end" | "center" | "position", axis: 0 | 1, value: number): SketchEntity {
  if (entity.type === "point" && key === "position") {
    const position: [number, number] = [...entity.position]; position[axis] = value;
    return { ...entity, position };
  }
  if ((entity.type === "circle" || entity.type === "ellipse") && key === "center") {
    const center: [number, number] = [...entity.center]; center[axis] = value;
    return { ...entity, center };
  }
  if (entity.type === "line" && (key === "start" || key === "end")) {
    const point: [number, number] = [...entity[key]]; point[axis] = value;
    return { ...entity, [key]: point };
  }
  if (entity.type === "arc" && (key === "start" || key === "through" || key === "end")) {
    const point: [number, number] = [...entity[key]]; point[axis] = value;
    return authorSketchArc({ ...entity, [key]: point });
  }
  return entity;
}
const Viewport = lazy(() => import("./Viewport"));
const initialView: ViewOptions = {
  projection: "orthographic",
  preset: "iso",
  reset: 0,
  grid: true,
  axes: true,
  clip: false,
  explode: true,
  opacity: 1,
  bbox: false,
  dimensions: true,
};
function Modal({
  title,
  children,
  onClose,
  wide = false,
}: {
  title: string;
  children: ReactNode;
  onClose: () => void;
  wide?: boolean;
}) {
  const dialogRef = useRef<HTMLElement>(null),
    closeRef = useRef(onClose);
  closeRef.current = onClose;
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    const focusable = () =>
      Array.from(
        dialogRef.current?.querySelectorAll<HTMLElement>(
          'button:not(:disabled),input:not(:disabled),select:not(:disabled),[tabindex="0"]',
        ) ?? [],
      );
    (
      dialogRef.current?.querySelector<HTMLElement>("[autofocus]") ??
      focusable()[0]
    )?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") closeRef.current();
      if (e.key === "Tab") {
        const all = focusable();
        const first = all[0],
          last = all[all.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last?.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first?.focus();
        }
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      previous?.focus();
    };
  }, []);
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <section
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className={`modal ${wide ? "wide" : ""}`}
        onClick={(e) => e.stopPropagation()}
      >
        <header>
          <h2>{title}</h2>
          <button className="icon-button" onClick={onClose} aria-label="关闭">
            <X size={18} />
          </button>
        </header>
        {children}
      </section>
    </div>
  );
}
function SketchNumberField({ label, value, disabled, min, max, onChange }: {
  label: string; value: number; disabled: boolean; min?: number; max?: number; onChange: (value: number) => void;
}) {
  return <label className="sketch-value-field">{label}<input aria-label={label} type="number" step="any"
    min={min} max={max} disabled={disabled} value={Number.isFinite(value) ? value : ""}
    onChange={(event) => onChange(event.currentTarget.value === "" ? Number.NaN : event.currentTarget.valueAsNumber)} /></label>;
}
function namedParameterDraft(project: Project, changes: PendingChange[]) {
  const pending = [...changes].reverse().find((change) => change.tool === "set_named_parameters");
  const parsed = pending && namedParameterArgumentsSchema.safeParse(pending.arguments);
  return parsed && parsed.success ? parsed.data : { parameters: project.named_parameters, bindings: project.parameter_bindings };
}
function NamedParametersDialog({ onClose }: { onClose: () => void }) {
  const state = useDesign(), project = state.project!;
  const expressionInputs = useRef(new Map<string, HTMLInputElement>());
  const [source] = useState({ id: project.id, version: project.current_version });
  const [draft, setDraft] = useState(() => structuredClone(namedParameterDraft(project, state.pendingChanges)));
  const [error, setError] = useState("");
  const role = state.projects.find((item) => item.id === project.id)?.role;
  const stale = project.id !== source.id || project.current_version !== source.version;
  const disabled = !!state.busy || stale || (!state.user?.is_admin && role !== "owner" && role !== "editor");
  const dirty = JSON.stringify(draft) !== JSON.stringify(namedParameterDraft(project, state.pendingChanges));
  const close = () => { if (!dirty || window.confirm("放弃未暂存的命名参数修改？")) onClose(); };
  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ""; };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
  const targets = parameterTargets(project);
  const sources = parameterTargets({ features: project.features.filter((feature) =>
    !stagedFeatureSuppression(feature, state.pendingChanges)), sketches: project.sketches });
  const updateParameter = (index: number, patch: Partial<NamedParameter>) => {
    setError("");
    setDraft((current) => ({ ...current, parameters: current.parameters.map((parameter, at) => at === index
      ? { ...parameter, ...patch, value: null } : { ...parameter, value: null }) }));
  };
  const updateBinding = (index: number, patch: Partial<ParameterBinding>) => {
    setError(""); setDraft((current) => ({ ...current, parameters: current.parameters.map((parameter) => ({ ...parameter, value: null })),
      bindings: current.bindings.map((binding, at) => at === index ? { ...binding, ...patch } : binding) }));
  };
  const referenceSelect = (key: string, expression: string, update: (value: string) => void) => <select
    aria-label={`${key} 插入尺寸引用`} disabled={disabled || !sources.length} value="" onChange={(event) => {
      const input = expressionInputs.current.get(key), reference = event.currentTarget.value;
      const start = input?.selectionStart ?? expression.length;
      const value = insertDimensionReference(expression, reference, start,
        input?.selectionEnd ?? expression.length);
      if (value === null) { setError("表达式最多512字符"); return; }
      update(value);
      requestAnimationFrame(() => { input?.focus(); const position = start + reference.length;
        input?.setSelectionRange(position, position); });
    }}>
    <option value="">插入尺寸引用</option>
    {sources.map((target) => <option key={bindingKey(target)} value={dimensionReference(target)}>
      {target.label} · {target.unit === "scalar" ? "无量纲" : target.unit}</option>)}
  </select>;
  return <Modal title="命名参数" wide onClose={close}>
    <form onSubmit={async (event) => {
      event.preventDefault();
      if (disabled) return;
      const parsed = namedParameterArgumentsSchema.safeParse(draft);
      if (!parsed.success) { setError(parsed.error.issues[0]?.message ?? "参数无效"); return; }
      const result = await state.tool("set_named_parameters", parsed.data, "修改命名参数");
      if (result && typeof result === "object" && "pending" in result) onClose();
    }}>
      <div className="modal-content named-parameters">
        <div className="section-label">参数 <span>{draft.parameters.length} / 100</span></div>
        {draft.parameters.map((parameter, index) => <article className="named-parameter-row" key={index}>
          <label className="stacked-label">名称<input aria-label={`参数 ${index + 1} 名称`} required maxLength={64}
            disabled={disabled} value={parameter.name} onChange={(event) => updateParameter(index, { name: event.target.value })} /></label>
          <label className="stacked-label">表达式<input aria-label={`参数 ${index + 1} 表达式`} required maxLength={512}
            ref={(input) => { if (input) expressionInputs.current.set(`参数 ${index + 1}`, input); else expressionInputs.current.delete(`参数 ${index + 1}`); }}
            title={'支持 + − * /、括号、参数名称、20 mm及尺寸引用：${feature:left.length}、${sketch:profile.radius}'}
            placeholder="20 mm" disabled={disabled} value={parameter.expression} onChange={(event) => updateParameter(index, { expression: event.target.value })} />
            {referenceSelect(`参数 ${index + 1}`, parameter.expression, (expression) => updateParameter(index, { expression }))}</label>
          <label className="stacked-label">单位<select aria-label={`参数 ${index + 1} 单位`} disabled={disabled}
            value={parameter.unit} onChange={(event) => updateParameter(index, { unit: event.target.value as NamedParameter["unit"] })}>
            {namedParameterUnits.map((unit) => <option key={unit} value={unit}>{unit === "scalar" ? "无量纲" : unit}</option>)}
          </select></label>
          <div className="named-parameter-value"><output aria-label={`参数 ${index + 1} 结果`}>{parameter.value === null ? "—" : Number(parameter.value.toPrecision(10))}</output>
            <button type="button" className="text-button danger-text" aria-label={`删除参数 ${index + 1}`} disabled={disabled}
              onClick={() => setDraft((current) => ({ ...current, parameters: current.parameters.filter((_, at) => at !== index)
                .map((parameter) => ({ ...parameter, value: null })) }))}><Trash2 size={14} /></button></div>
        </article>)}
        <button type="button" className="secondary" disabled={disabled || draft.parameters.length >= 100}
          onClick={() => setDraft((current) => ({ ...current, parameters: [...current.parameters,
            { name: "", expression: "", unit: "mm", value: null }] }))}><Plus size={14} />添加参数</button>
        <div className="section-label">尺寸绑定 <span>{draft.bindings.length} / 200</span></div>
        {draft.bindings.map((binding, index) => <article className="named-binding-row" key={index}>
          <label className="stacked-label">目标<select aria-label={`绑定 ${index + 1} 目标`} disabled={disabled} value={bindingKey(binding)}
            onChange={(event) => { const target = targets.find((target) => bindingKey(target) === event.target.value);
              if (target) updateBinding(index, { target: target.target, target_id: target.target_id, field: target.field }); }}>
            {!targets.some((target) => bindingKey(target) === bindingKey(binding)) && <option value={bindingKey(binding)}>目标已失效：{binding.target_id} · {binding.field}</option>}
            {targets.map((target) => <option key={bindingKey(target)} value={bindingKey(target)}>{target.label} · {target.unit === "scalar" ? "无量纲" : target.unit}</option>)}
          </select></label>
          <label className="stacked-label">表达式<input aria-label={`绑定 ${index + 1} 表达式`} required maxLength={512}
            ref={(input) => { if (input) expressionInputs.current.set(`绑定 ${index + 1}`, input); else expressionInputs.current.delete(`绑定 ${index + 1}`); }}
            title={'支持参数名称、单位和尺寸引用：${feature:left.length}、${sketch:profile.radius}'}
            placeholder="width / 2" disabled={disabled} value={binding.expression} onChange={(event) => updateBinding(index, { expression: event.target.value })} />
            {referenceSelect(`绑定 ${index + 1}`, binding.expression, (expression) => updateBinding(index, { expression }))}</label>
          <button type="button" className="text-button danger-text" aria-label={`删除绑定 ${index + 1}`} disabled={disabled}
            onClick={() => setDraft((current) => ({ ...current, parameters: current.parameters.map((parameter) => ({ ...parameter, value: null })),
              bindings: current.bindings.filter((_, at) => at !== index) }))}><Trash2 size={14} /></button>
        </article>)}
        <button type="button" className="secondary" disabled={disabled || !targets.length || draft.bindings.length >= 200}
          onClick={() => { const target = targets.find((target) => !draft.bindings.some((binding) => bindingKey(binding) === bindingKey(target)));
            if (!target) { setError("所有尺寸均已绑定"); return; }
            setDraft((current) => ({ ...current, parameters: current.parameters.map((parameter) => ({ ...parameter, value: null })), bindings: [...current.bindings,
              { target: target.target, target_id: target.target_id, field: target.field, expression: "" }] })); }}><Plus size={14} />添加绑定</button>
        {(error || stale) && <p className="warning-text" role="alert">{stale ? "项目版本已变化，请关闭后重新编辑命名参数" : error}</p>}
      </div>
      <footer><button type="button" className="secondary" onClick={close}>取消</button>
        <button className="primary" disabled={disabled || !dirty}>暂存参数与绑定</button></footer>
    </form>
  </Modal>;
}
function SketchPatternFields({ constraint, label, disabled, onApply }: {
  constraint: SketchConstraint; label: string; disabled: boolean; onApply: (count: number, point: [number, number], angle: number, rows: number) => void;
}) {
  const pattern = constraint.pattern!, circular = "center_mm" in pattern, rectangular = "column_count" in pattern, sourceCount = pattern.source_count;
  const groups = constraint.entity_ids.length / sourceCount, columns = rectangular ? pattern.column_count : groups;
  const [count, setCount] = useState(columns), [rows, setRows] = useState(groups / columns);
  const [point, setPoint] = useState<[number, number]>(circular ? pattern.center_mm : pattern.step_mm);
  const [angle, setAngle] = useState(circular ? pattern.step_degrees : 90);
  const reset = () => { setCount(columns); setRows(groups / columns);
    setPoint(circular ? pattern.center_mm : pattern.step_mm); setAngle(circular ? pattern.step_degrees : 90); };
  useEffect(reset, [constraint]);
  return <div onKeyDown={(event) => { if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); reset(); } }}>
    <SketchNumberField label={`${label} ${rectangular ? "列数" : "数量"}（含原件）`} value={count} min={rectangular ? 1 : 2} max={Math.floor(64 / sourceCount)} disabled={disabled} onChange={setCount} />
    {rectangular && <SketchNumberField label={`${label} 行数（含原件）`} value={rows} min={1} max={Math.floor(64 / sourceCount)} disabled={disabled} onChange={setRows} />}
    <div className="sketch-origin-fields">{([0, 1] as const).map((axis) => <SketchNumberField key={axis}
      label={`${label} ${circular ? "圆心" : "步距"} ${axis ? "Y" : "X"}（mm）`} value={point[axis]} min={-10000} max={10000} disabled={disabled}
      onChange={(value) => setPoint((current) => axis ? [current[0], value] : [value, current[1]])} />)}</div>
    {circular && <SketchNumberField label={`${label} 角步距（°）`} value={angle} min={-360} max={360} disabled={disabled} onChange={setAngle} />}
    <button type="button" className="secondary" aria-label={`${label} 更新阵列`} disabled={disabled} onClick={() => onApply(count, point, angle, rows)}>更新阵列</button>
  </div>;
}
function SketchEditorDialog({ onClose, topologySelection, onPickFace }: {
  onClose: () => void; topologySelection: TopologySelection | null; onPickFace: () => void;
}) {
  const state = useDesign(), project = state.project!;
  const sources = currentHistorySources(project, state.pendingChanges);
  const currentDatum = (datum: Datum, definitionId: string) => datum.status === "valid"
    && sources.instances.some((instance) => instance.definition_id === definitionId)
    && (!datum.topology_source || !datum.topology_source.topology_origin && datum.topology_source.design_version === project.current_version);
  const role = state.projects.find((item) => item.id === project.id)?.role;
  const canWrite = !!state.user?.is_admin || role === "owner" || role === "editor";
  const planeDatums = project.part_definitions.flatMap((definition) => {
    const pending = state.pendingChanges.filter((change) => change.tool === "create_datum"
      && change.arguments.definition_id === definition.definition_id)
      .map((change) => change.arguments.datum as Datum);
    return [...definition.datums, ...pending].filter((datum) => datum.kind === "plane" && currentDatum(datum, definition.definition_id))
      .map((datum) => ({ definition, datum, key: `${definition.definition_id}|${datum.datum_id}` }));
  });
  const [selectedId, setSelectedId] = useState(project.sketches[0]?.sketch_id ?? "");
  const [draft, setDraft] = useState<Sketch | null>(() => project.sketches[0] ? structuredClone(project.sketches[0]) : null);
  const [isNew, setIsNew] = useState(false), [dirty, setDirty] = useState(false), [stale, setStale] = useState(false);
  const [baseVersion, setBaseVersion] = useState(project.current_version), [localError, setLocalError] = useState("");
  const [selectedEntities, setSelectedEntities] = useState<string[]>([]);
  const [selectedConstraint, setSelectedConstraint] = useState<string | null>(null);
  const [quickKind, setQuickKind] = useState<SketchConstraintKind>("length");
  const [quickDriving, setQuickDriving] = useState(true);
  const [solving, setSolving] = useState(false);
  const [preview, setPreview] = useState<{ draft: Sketch; value: SketchPreview } | null>(null);
  const previewRequest = useRef<AbortController | null>(null);
  const constraintList = useRef<HTMLDivElement>(null);
  const currentPreview = (!project.sketches.some((sketch) => sketch.sketch_id === selectedId)
    || sources.sketches.some((sketch) => sketch.sketch_id === selectedId))
    && preview?.draft === draft && preview.value.source_version === project.current_version ? preview.value : null;
  useEffect(() => () => previewRequest.current?.abort(), []);
  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ""; };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
  useEffect(() => {
    setSelectedEntities([]); setSelectedConstraint(null); setPreview(null);
    previewRequest.current?.abort(); setSolving(false);
  }, [selectedId]);
  useEffect(() => {
    setSelectedEntities((ids) => {
      const remaining = ids.filter((id) => draft?.entities.some((entity) => entity.entity_id === id));
      return remaining.length === ids.length ? ids : remaining;
    });
    setSelectedConstraint((id) => draft?.constraints.some((constraint) => constraint.constraint_id === id) ? id : null);
  }, [draft]);
  const focusConstraint = (id: string | null) => {
    if (!id) return;
    const card = constraintList.current?.querySelector<HTMLElement>(`[data-constraint-id="${id}"]`);
    card?.scrollIntoView({ block: "nearest" });
    card?.querySelector<HTMLInputElement>("input")?.focus({ preventScroll: true });
  };
  useEffect(() => { focusConstraint(selectedConstraint); }, [selectedConstraint]);
  const pendingById = new Map<string, Sketch>();
  state.pendingChanges.forEach((change) => {
    if (!["create_sketch", "update_sketch"].includes(change.tool)) return;
    const sketch = change.arguments.sketch as Sketch | undefined;
    if (sketch) pendingById.set(sketch.sketch_id, sketch);
  });
  const sketchOptions = [...project.sketches];
  pendingById.forEach((sketch, id) => {
    if (!sketchOptions.some((item) => item.sketch_id === id)) sketchOptions.push(sketch);
  });
  const pendingForDraft = !!draft && (pendingById.has(draft.sketch_id) || state.pendingChanges.some(
    (change) => change.tool === "delete_sketch" && change.arguments.sketch_id === draft.sketch_id));
  const sourceSketch = draft && project.sketches.find((item) => item.sketch_id === draft.sketch_id);
  const dormant = !!sourceSketch && !sources.sketches.some((sketch) => sketch.sketch_id === sourceSketch.sketch_id);
  const currentTopologySelection = topologySelection && sources.instances.some((instance) => instance.instance_id === topologySelection.partId)
    ? topologySelection : null;
  const selectedFaceFrame = currentTopologySelection ? faceFrameInDefinition(project, currentTopologySelection) : null;
  const selectedInstance = topologySelection && project.instances.find((item) => item.instance_id === topologySelection.partId);
  const selectedDefinition = selectedInstance && project.part_definitions.find((item) => item.definition_id === selectedInstance.definition_id);
  const stagedVersionConflict = state.pendingChanges.length > 0
    && (state.pendingProjectId !== project.id || state.pendingBaseVersion !== project.current_version);
  useEffect(() => {
    if (!draft || project.current_version === baseVersion) return;
    if (stagedVersionConflict || dirty) { setStale(true); return; }
    const current = project.sketches.find((item) => item.sketch_id === draft.sketch_id);
    if (current && !pendingById.has(draft.sketch_id)) {
      if (dirty && current.modified_at !== draft.modified_at) { setStale(true); return; }
      if (!dirty) { setDraft(structuredClone(current)); setIsNew(false); }
    } else if (!current && !isNew) { setStale(true); return; }
    setBaseVersion(project.current_version);
    setStale(false);
  }, [project.current_version, project.sketches, state.pendingChanges.length]);
  const editable = !!draft && canWrite && !state.busy && !pendingForDraft && !stale && !solving;
  const updateDraft = (change: (sketch: Sketch) => Sketch, resolved = false) => {
    if (!draft) return;
    const next = change(draft);
    if (!resolved && !projectionGeometryUnchanged(draft, next)) { setLocalError(projectionLockedMessage); return; }
    const bound = namedParameterDraft(project, state.pendingChanges).bindings.filter((binding) => binding.target === "sketch_constraint" && binding.target_id === draft.sketch_id);
    if (bound.some((binding) => JSON.stringify(draft.constraints.find((item) => item.constraint_id === binding.field))
      !== JSON.stringify(next.constraints.find((item) => item.constraint_id === binding.field)))) {
      setLocalError("该约束由命名参数驱动；请先在命名参数中移除绑定"); return;
    }
    setDraft(next);
    setDirty(true);
    setLocalError("");
  };
  const selectSketch = (id: string) => {
    if (id === selectedId && !stale) return;
    if (dirty && !window.confirm("放弃当前尚未暂存的草图修改？")) return;
    setSelectedId(id);
    const selected = pendingById.get(id) ?? project.sketches.find((item) => item.sketch_id === id);
    setDraft(selected ? structuredClone(selected) : null);
    setIsNew(!!selected && !project.sketches.some((item) => item.sketch_id === id));
    setDirty(false);
    setStale(false);
    setBaseVersion(project.current_version);
    setLocalError("");
  };
  const startNewSketch = () => {
    if (dirty && !window.confirm("放弃当前尚未暂存的草图修改并新建草图？")) return;
    const sketch = makeSketch();
    setSelectedId(sketch.sketch_id);
    setDraft(sketch);
    setIsNew(true);
    setDirty(true);
    setStale(false);
    setBaseVersion(project.current_version);
    setLocalError("");
  };
  const close = () => {
    if (dirty && !window.confirm("放弃当前尚未暂存的草图修改并关闭？")) return;
    onClose();
  };
  const pickFace = () => {
    if (dirty && !window.confirm("放弃当前尚未暂存的草图修改，然后在视口选择一个平面面？")) return;
    onPickFace();
  };
  const createDatumFromFace = async () => {
    if (!topologySelection || !selectedFaceFrame || !selectedDefinition || !editable || state.pendingChanges.length) return;
    const datum: Datum = {
      datum_id: `face_${crypto.randomUUID().replaceAll("-", "")}`,
      name: `${topologySelection.partName} 平面面基准`, kind: "plane",
      pose: { translation_mm: selectedFaceFrame.point, rotation_xyzw: quaternionForNormal(selectedFaceFrame.normal) },
      topology_source: { kind: "face", part_id: topologySelection.partId, reference_id: topologySelection.reference.reference_id,
        fingerprint: topologySelection.reference.fingerprint, design_version: topologySelection.designVersion, topology_origin: null },
      status: "valid", invalid_reason: null,
    };
    const result = await state.tool("create_datum", { definition_id: selectedDefinition.definition_id, datum }, "创建 B-rep 面基准");
    if (result === undefined) return;
  };
  const updateEntity = (id: string, change: (entity: SketchEntity) => SketchEntity) => updateDraft((sketch) => ({
    ...sketch, entities: sketch.entities.map((entity) => entity.entity_id === id ? change(entity) : entity),
  }));
  const addEntity = (type: SketchEntity["type"]) => {
    if (!draft || draft.entities.length >= 64) return;
    const id = `entity_${crypto.randomUUID().replaceAll("-", "")}`;
    const entity: SketchEntity = type === "point"
      ? { entity_id: id, type, position: [0, 0], construction: true }
      : type === "line"
      ? { entity_id: id, type, start: [0, 0], end: [10, 0], construction: false }
      : type === "arc"
        ? authorSketchArc({ entity_id: id, type, start: [0, 0], through: [5, 5], end: [10, 0], construction: false })
        : type === "circle" ? { entity_id: id, type, center: [0, 0], radius: 5, construction: false }
          : type === "ellipse" ? { entity_id: id, type, center: [0, 0], major_radius: 10, minor_radius: 5, rotation_degrees: 0, construction: false }
            : { entity_id: id, type, control_points: [[8, 0], [0, 8], [-8, 0], [0, -8]], construction: false };
    updateDraft((sketch) => ({ ...sketch, entities: [...sketch.entities, entity] }));
  };
  const removeEntity = (entityId: string) => {
    if (!draft) return;
    const next = removeSketchEntities(draft, [entityId]);
    const linked = draft.constraints.filter((item) => !next.constraints.includes(item)).length;
    const removedCount = draft.entities.length - next.entities.length;
    if (linked && !window.confirm(removedCount > 1 ? `删除 ${removedCount} 个实体，并移除 ${linked} 个约束？`
      : `删除实体会同时移除 ${linked} 个引用它的约束。继续？`)) return;
    updateDraft(() => next); setSelectedEntities([]); setSelectedConstraint(null);
  };
  const addConstraint = () => {
    if (!draft || !draft.entities.length || draft.constraints.length >= 128) return;
    const constraint: SketchConstraint = {
      constraint_id: `constraint_${crypto.randomUUID().replaceAll("-", "")}`,
      kind: "fixed", entity_ids: [draft.entities[0].entity_id], value: null, positions: null, driving: true,
    };
    updateDraft((sketch) => ({ ...sketch, constraints: [...sketch.constraints, constraint] }));
  };
  const addSelectedConstraint = () => {
    if (!draft || !editable || draft.constraints.length >= 128) return;
    const entities = selectedEntities.map((id) => draft.entities.find((entity) => entity.entity_id === id)!).filter(Boolean);
    if (entities.length !== constraintEntityCount(quickKind)
      || entities.some((entity, slot) => !constraintEntityTypes(quickKind, slot).includes(entity.type))
      || quickKind === "offset" && entities[0]?.type !== entities[1]?.type
      || quickKind === "tangent" && !tangentPairSupported(entities.map((entity) => entity.type))) {
      setLocalError(quickKind === "symmetry" ? "请依次选择 A、B 两个锚点，再选择参考点中心或直线轴。"
        : quickKind === "tangent" ? "相切需要线/弧端点配对，或圆与圆/弧配对。"
          : `请在画布选择 ${twoEntityConstraints.has(quickKind) ? "两个" : "一个"}适用于“${sketchConstraintNames[quickKind]}”的实体。`); return;
    }
    const first = entities[0];
    const radius = first.type === "circle" ? first.radius : first.type === "arc" ? arcGeometry(first)?.radius : undefined;
    const from = entityPoint(first, 1), to = entities[1] ? entityPoint(entities[1], 0) : from;
    const defaults: Partial<Record<SketchConstraintKind, number>> = {
      length: first.type === "line" ? Math.hypot(first.end[0] - first.start[0], first.end[1] - first.start[1]) : 10,
      radius: radius ?? 5, diameter: radius === undefined ? 10 : 2 * radius,
      distance: Math.hypot(to[0] - from[0], to[1] - from[1]),
      horizontal_distance: to[0] - from[0], vertical_distance: to[1] - from[1],
      angle: 90, orientation: 0, arc_angle: 90, fixed_point: 0.5, offset: 1,
    };
    const driving = !referenceConstraints.has(quickKind) || quickDriving;
    const constraint: SketchConstraint = { constraint_id: `constraint_${crypto.randomUUID().replaceAll("-", "")}`,
      kind: quickKind, entity_ids: selectedEntities, value: driving ? defaults[quickKind] ?? null : null,
      positions: distanceConstraints.has(quickKind) || quickKind === "symmetry" ? [1, 0] : null, driving };
    const next = { ...draft, constraints: [...draft.constraints, constraint] };
    const parsed = sketchSchema.safeParse(next);
    if (!parsed.success) { setLocalError(parsed.error.issues[0]?.message ?? "约束不适用"); return; }
    updateDraft(() => next); setSelectedConstraint(constraint.constraint_id);
  };
  const selectedProjection = draft ? modelProjectionSelection(project, currentTopologySelection, draft) : null;
  const selectedSection = draft ? modelSectionSelection(project, currentTopologySelection, draft) : null;
  const selectedEllipseSection = draft ? modelEllipseSectionSelection(project, currentTopologySelection, draft) : null;
  const [lineSection, setLineSection] = useState<{ draft: Sketch; selection: TopologySelection; project: typeof project; value: LineSectionSelection } | null>(null);
  useEffect(() => {
    let active = true;
    setLineSection(null);
    if (draft && currentTopologySelection) void modelLineSectionSelection(project, currentTopologySelection, draft).then((value) => {
      if (active && value) setLineSection({ draft, selection: currentTopologySelection, project, value });
    }).catch(() => { if (active) setLineSection(null); });
    return () => { active = false; };
  }, [project, draft, topologySelection, state.pendingChanges]);
  const selectedLineSection = lineSection?.draft === draft && lineSection.selection === topologySelection && lineSection.project === project ? lineSection.value : null;
  const solveDraft = async (projection?: SketchProjectionRequest, section?: SketchSectionRequest) => {
    if (!draft || !editable || dormant) return;
    const parsed = (projection || section ? sketchProjectionDraftSchema : sketchSchema).safeParse(draft);
    if (!parsed.success) { setLocalError(parsed.error.issues[0]?.message ?? "草图参数无效"); return; }
    const controller = new AbortController(); previewRequest.current = controller;
    setSolving(true); setLocalError(""); setPreview(null);
    try {
      const value = await previewSketch(project.id, baseVersion, parsed.data, controller.signal, projection, section);
      if (!controller.signal.aborted) setPreview({ draft, value });
    } catch (error) {
      if (!controller.signal.aborted) setLocalError(error instanceof Error ? error.message : "草图求解失败");
    } finally {
      if (previewRequest.current === controller) { previewRequest.current = null; setSolving(false); }
    }
  };
  useEffect(() => {
    if (draft && !isNew && !dirty && editable && !dormant) void solveDraft();
  }, [draft?.sketch_id, baseVersion]);
  const deleteSketch = async () => {
    if (!draft || !editable || !window.confirm(`删除草图“${draft.name}”？引用此草图的特征或图纸标注必须先移除。`)) return;
    if (!sourceSketch) { setDraft(null); setSelectedId(""); setDirty(false); return; }
    const result = await state.tool("delete_sketch", { sketch_id: draft.sketch_id }, "删除草图");
    if (result !== undefined) onClose();
  };
  const changeConstraintKind = (constraint: SketchConstraint, kind: SketchConstraintKind) => {
    if (!draft) return;
    let compatible = draft.entities.filter((entity) => constraintEntityTypes(kind).includes(entity.type));
    const sourceIds = constraint.kind === "symmetry" ? constraint.entity_ids.slice(0, 2) : constraint.entity_ids;
    const preferred = (kind === "symmetry" ? sourceIds : [...new Set(sourceIds)]).flatMap((id) => compatible.filter((entity) => entity.entity_id === id));
    compatible = [...preferred, ...compatible.filter((entity) => !sourceIds.includes(entity.entity_id))];
    if (kind === "equal" && compatible.length) compatible = compatible.filter((entity) =>
      (entity.type === "line") === (compatible[0].type === "line"));
    if (kind === "offset" && compatible.length) compatible = compatible.filter((entity) => entity.type === compatible[0].type);
    if (kind === "tangent") {
      const pair = compatible.flatMap((first, index) => compatible.slice(index + 1).map((second) => [first, second] as const))
        .find(([first, second]) => tangentPairSupported([first.type, second.type]));
      if (!pair) return;
      compatible = [...pair, ...compatible.filter((entity) => !pair.includes(entity))];
    }
    if (pointCurveConstraints.has(kind)) {
      const point = compatible.find((entity) => entity.type === "point"), curve = compatible.find((entity) => entity.type !== "point");
      if (!point || !curve) return;
      compatible = [point, curve];
    }
    const count = kind === "symmetry" ? 2 : constraintEntityCount(kind);
    if (compatible.length < count) return;
    const ids = compatible.slice(0, count).map((entity) => entity.entity_id);
    if (kind === "symmetry") ids.push(constraint.kind === "symmetry" ? constraint.entity_ids[2] : "");
    const first = compatible[0];
    const radius = first.type === "circle" ? first.radius : first.type === "arc" ? arcGeometry(first)?.radius : undefined;
    const positions: [number, number] | null = distanceConstraints.has(kind) || kind === "symmetry" ? constraint.positions ?? [1, 0] : null;
    const from = entityPoint(first, positions?.[0] ?? 1), to = entityPoint(compatible[1] ?? first, positions?.[1] ?? 0);
    const defaults: Partial<Record<SketchConstraintKind, number>> = {
      fixed_point: 0.5, angle: 90, length: 10, distance: Math.hypot(to[0] - from[0], to[1] - from[1]), radius: radius ?? 5,
      horizontal_distance: to[0] - from[0], vertical_distance: to[1] - from[1],
      diameter: radius === undefined ? 10 : 2 * radius, orientation: 0, arc_angle: 90, offset: 1,
    };
    const driving = constraint.driving || !referenceConstraints.has(kind);
    const value = !driving ? null : distanceConstraints.has(kind) && kind !== constraint.kind ? defaults[kind]!
      : kind === "diameter" ? (constraint.kind === "radius" && constraint.value !== null ? constraint.value * 2
      : constraint.kind === "diameter" ? constraint.value ?? defaults.diameter! : defaults.diameter!)
      : kind === "radius" && constraint.kind === "diameter" && constraint.value !== null ? constraint.value / 2
        : valueConstraints.has(kind) ? constraint.value ?? defaults[kind] ?? 1 : null;
    if (kind === "distance" && value !== null && value <= 0) {
      setLocalError("所选锚点重合，欧式间距必须为正数；请选择不同锚点。"); return;
    }
    updateDraft((sketch) => ({ ...sketch, constraints: sketch.constraints.map((item) => item.constraint_id === constraint.constraint_id
      ? { ...item, kind, entity_ids: ids, value, positions, driving } : item) }));
  };
  const changeConstraint = (id: string, change: (constraint: SketchConstraint) => SketchConstraint) => updateDraft((sketch) => ({
    ...sketch, constraints: sketch.constraints.map((item) => item.constraint_id === id ? change(item) : item),
  }));
  const changeConstraintMode = (constraint: SketchConstraint, driving: boolean) => {
    const measurement = currentPreview?.report.reference_dimensions.find((item) => item.constraint_id === constraint.constraint_id && item.kind === constraint.kind);
    const seed = driving && measurement && (!["length", "distance", "radius", "diameter"].includes(constraint.kind) || measurement.value > 0)
      ? measurement.value : null;
    changeConstraint(constraint.constraint_id, (current) => ({ ...current, driving, value: seed }));
    if (driving && seed === null) setLocalError("请为驱动尺寸明确输入数值；未求解或不合法的参考实测不能作为目标。");
  };
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!draft || !editable || !dirty || baseVersion !== project.current_version) return;
    const parsed = sketchSchema.safeParse({ ...draft, name: draft.name.trim(), modified_at: new Date().toISOString() });
    if (!parsed.success) { setLocalError(parsed.error.issues[0]?.message ?? "草图参数无效"); return; }
    const exists = project.sketches.some((item) => item.sketch_id === draft.sketch_id);
    const result = await state.tool(exists ? "update_sketch" : "create_sketch", { sketch: parsed.data }, "保存草图修改") as { pending?: boolean } | undefined;
    if (result?.pending) onClose();
  };
  const pointFields = (entity: SketchEntity, entityLabel: string, key: "start" | "through" | "end" | "center" | "position", point: [number, number], label: string) =>
    [0, 1].map((axis) => <SketchNumberField key={`${key}-${axis}`} label={`${entityLabel} ${label} ${axis ? "Y" : "X"}`}
      value={point[axis]} disabled={!editable || !!draft && isProjectedEntity(draft, entity.entity_id)} onChange={(value) => updateEntity(entity.entity_id,
        (current) => moveSketchPoint(current, key, axis as 0 | 1, value))} />);
  const coordinates = (entity: SketchEntity, label: string) => dormant && !!draft && isProjectedEntity(draft, entity.entity_id)
    ? <span className="muted small">未参与</span> : entity.type === "point"
    ? <>{pointFields(entity, label, "position", entity.position, "位置")}</>
    : entity.type === "line"
    ? <>{pointFields(entity, label, "start", entity.start, "起点")}{pointFields(entity, label, "end", entity.end, "终点")}</>
    : entity.type === "arc"
      ? <>{pointFields(entity, label, "start", entity.start, "起点")}{pointFields(entity, label, "through", entity.through, "经过点")}{pointFields(entity, label, "end", entity.end, "终点")}</>
      : entity.type === "ellipse"
      ? <>{pointFields(entity, label, "center", entity.center, "中心")}<SketchNumberField label={`${label} 长半轴`} value={entity.major_radius}
        min={0.000001} disabled={!editable || !!draft && isProjectedEntity(draft, entity.entity_id)} onChange={(major_radius) => updateEntity(entity.entity_id,
          (current) => current.type === "ellipse" ? { ...current, major_radius } : current)} />
        <SketchNumberField label={`${label} 短半轴`} value={entity.minor_radius} min={0.000001} disabled={!editable || !!draft && isProjectedEntity(draft, entity.entity_id)}
          onChange={(minor_radius) => updateEntity(entity.entity_id, (current) => current.type === "ellipse" ? { ...current, minor_radius } : current)} />
        <SketchNumberField label={`${label} 旋转角`} value={entity.rotation_degrees} min={-360} max={360} disabled={!editable || !!draft && isProjectedEntity(draft, entity.entity_id)}
          onChange={(rotation_degrees) => updateEntity(entity.entity_id, (current) => current.type === "ellipse" ? { ...current, rotation_degrees } : current)} /></>
      : entity.type === "spline"
      ? <>{entity.control_points.map((point, index) => [0, 1].map((axis) => <SketchNumberField key={`${index}-${axis}`}
        label={`${label} 控制点 ${index + 1} ${axis ? "Y" : "X"}`} value={point[axis]} disabled={!editable}
        onChange={(value) => updateEntity(entity.entity_id, (current) => {
          if (current.type !== "spline") return current;
          const control_points = current.control_points.map((item) => [...item] as [number, number]);
          control_points[index][axis] = value;
          return { ...current, control_points };
        })} />))}</>
      : <>{pointFields(entity, label, "center", entity.center, "圆心")}<SketchNumberField label={`${label} 半径`} value={entity.radius}
        min={0.000001} disabled={!editable || !!draft && isProjectedEntity(draft, entity.entity_id)} onChange={(radius) => updateEntity(entity.entity_id,
          (current) => current.type === "circle" ? { ...current, radius } : current)} /></>;
  const report = dormant ? undefined : currentPreview?.report ?? (!dirty && !isNew && project.geometry?.design_version === project.current_version
    ? project.geometry.sketch_reports.find((item) => item.sketch_id === selectedId) : undefined);
  const statusName = dormant ? "未参与" : report?.status === "fully_constrained" ? "完全约束"
    : report?.status === "underconstrained" ? "欠约束"
      : report?.status === "overconstrained" ? "过约束（存在冗余）"
      : report?.status === "contradictory" ? "约束冲突"
        : report?.status === "invalid_geometry" ? "几何无效" : "未求解";
  return <Modal title="参数化草图" onClose={close} wide>
    <form onSubmit={submit}>
      <div className="modal-content sketch-editor-content">
        <div className="sketch-select-row">
          <label className="stacked-label">选择草图<select aria-label="选择草图" value={selectedId}
            onChange={(event) => selectSketch(event.target.value)}>
            <option value="">请选择草图</option>
            {sketchOptions.map((item) => <option key={item.sketch_id} value={item.sketch_id}>
              {item.name}{pendingById.has(item.sketch_id) ? " · 待保存" : ""}
            </option>)}
          </select></label>
          <button type="button" className="secondary" onClick={startNewSketch} disabled={!!state.busy || !canWrite}>新建草图</button>
          <button type="button" className="secondary" onClick={() => void deleteSketch()} disabled={!editable}>删除草图</button>
        </div>
        {draft && <>
          {(!dormant || !draft.constraints.some(isModelDerivedConstraint)) && <SketchCanvas key={draft.sketch_id} sketch={draft} disabled={!editable || dormant} onChange={(next) => updateDraft(() => next)}
            selectedEntityIds={selectedEntities} onSelectEntities={setSelectedEntities}
            selectedConstraintId={selectedConstraint} onSelectConstraint={(id) => { setSelectedConstraint(id); focusConstraint(id); }}
            solvedEntities={currentPreview?.entities} referenceDimensions={currentPreview?.report.reference_dimensions} />}
          <div className="sketch-quick-constraints">
            <label className="stacked-label">选中实体的约束<select aria-label="选中实体的约束" disabled={!editable}
              value={quickKind} onChange={(event) => setQuickKind(event.target.value as SketchConstraintKind)}>
              {Object.entries(sketchConstraintNames).filter(([kind]) => kind !== "model_projection" && kind !== "model_section" && kind !== "linear_pattern" && kind !== "circular_pattern" && kind !== "rectangular_pattern").map(([kind, name]) => <option key={kind} value={kind}>{name}</option>)}
            </select></label>
            {referenceConstraints.has(quickKind) && <label className="stacked-label">新尺寸模式<select aria-label="新尺寸模式" disabled={!editable}
              value={quickDriving ? "driving" : "reference"} onChange={(event) => setQuickDriving(event.target.value === "driving")}>
              <option value="driving">驱动尺寸</option><option value="reference">参考尺寸（只读实测）</option>
            </select></label>}
            <button type="button" className="secondary" disabled={!editable || !selectedEntities.length || draft.constraints.length >= 128}
              onClick={addSelectedConstraint}>约束选中实体</button>
            <button type="button" className="secondary" disabled={!editable || dormant} onClick={() => void solveDraft()}>求解草稿</button>
            {solving && <button type="button" className="secondary" onClick={() => { previewRequest.current?.abort(); setSolving(false); }}>取消求解</button>}
            {currentPreview && !["contradictory", "invalid_geometry"].includes(currentPreview.report.status) && <button
              type="button" className="secondary" disabled={!editable} onClick={() => {
                const next = currentPreview.sketch ?? { ...draft, entities: currentPreview.entities };
                updateDraft(() => next, true); setPreview({ draft: next, value: currentPreview });
              }}>采用求解位置</button>}
            <span className="muted small">{solving ? "正在求解草稿…" : `${selectedEntities.length} 个实体已选 · Shift 多选`}</span>
            {quickKind === "tangent" && <span className="muted small">线/弧在指定端点相切；圆与圆/弧按当前摆放选择内切或外切，接触点须落在弧段内。</span>}
            {quickKind === "midpoint" && <span className="muted small">一个参考点与一条直线或圆弧；圆弧中点取扫角的一半，不是弦中点。</span>}
            {quickKind === "point_on_line" && <span className="muted small">一个参考点位于直线的无限支撑线上，允许延长线；沿线位置仍可移动。</span>}
            {quickKind === "concentric" && <span className="muted small">两个圆或圆弧的圆心重合；半径可不同。</span>}
            {quickKind === "diameter" && <span className="muted small">圆或圆弧支撑圆的直径；圆弧不取弦长。</span>}
          </div>
        </>}
        {draft && <>
            <div className="sketch-solve-report" role="status">
              <strong>求解：{statusName}{report ? ` · ${report.degrees_of_freedom} 个自由度` : ""}</strong>
              {currentPreview && <p>草稿预览 · 来源 v{currentPreview.source_version} · 未保存</p>}
              {report ? <><p>{report.entity_count} 个实体 · {report.constraint_count} 个约束 · {report.wire_count} 个轮廓 · {report.closed_wire_count} 个闭合轮廓</p>
                {report.plane_frame && <p>全局平面原点：{report.plane_frame.origin_mm.map((value) => value.toFixed(2)).join(", ")} mm · 法向 {report.plane_frame.normal.map((value) => value.toFixed(3)).join(", ")}</p>}
                {report.diagnostics.map((item) => <p key={item}>{item}</p>)}</>
                : <p>点击“求解草稿”预览约束结果；保存版本时重新验证 CAD。</p>}
              {(dirty || pendingForDraft) && !currentPreview && <p>{pendingForDraft ? "草图变更已暂存；保存版本后重新求解。" : "草稿已改变；重新求解后显示当前报告与参考实测。"}</p>}
              {stale && <p className="warning-text">项目版本已变化。<button type="button" className="text-button" onClick={() => selectSketch(selectedId)}>载入当前版本</button></p>}
            </div>
        </>}
        {draft ? <div className="sketch-editor-grid">
          <section className="sketch-editor-section">
            <div className="sketch-editor-section-title"><strong>草图与实体</strong><span>坐标单位 · mm</span></div>
            <div className="sketch-face-source">
              {topologySelection ? <p>{topologySelection.partName} · {topologySelection.reference.kind === "face" ? "面" : topologySelection.reference.kind === "edge" ? "边" : "顶点"}
                · {topologySelection.reference.geometry_type} · v{topologySelection.designVersion}</p>
                : <p>选择视口中的唯一平面面，建立随来源引用检查的局部基准。</p>}
              <div className="sketch-add-buttons">
                <button type="button" className="secondary" disabled={!canWrite || !!state.busy} onClick={pickFace}>在视口选择面</button>
                <button type="button" className="secondary" disabled={!editable || !selectedFaceFrame || !selectedDefinition
                  || !!state.pendingChanges.length || topologySelection?.designVersion !== project.current_version}
                  onClick={() => void createDatumFromFace()}>从选中面建立基准</button>
                <button type="button" className="secondary" disabled={!editable || !selectedProjection || !!state.pendingChanges.length
                  || draft.entities.length >= 64 || draft.constraints.length >= 128}
                  onClick={() => selectedProjection && void solveDraft({ ...selectedProjection,
                    entity_id: `projection_${crypto.randomUUID().replaceAll("-", "")}`,
                    constraint_id: `constraint_${crypto.randomUUID().replaceAll("-", "")}` })}>投影选中边</button>
                <button type="button" className="secondary" disabled={!editable || (!selectedSection && !selectedLineSection) || !!state.pendingChanges.length
                  || draft.entities.length + (selectedLineSection ? 4 : 1) > 64 || draft.constraints.length >= 128}
                  onClick={() => {
                    const constraint_id = `constraint_${crypto.randomUUID().replaceAll("-", "")}`;
                    if (selectedLineSection) void solveDraft(undefined, { ...selectedLineSection, constraint_id,
                      face_references: selectedLineSection.face_references.map((item) => ({ ...item, entity_id: `section_${crypto.randomUUID().replaceAll("-", "")}` })) });
                    else if (selectedSection) void solveDraft(undefined, { ...selectedSection, constraint_id,
                      entity_id: `section_${crypto.randomUUID().replaceAll("-", "")}` });
                  }}>模型交线</button>
                <button type="button" className="secondary" disabled={!editable || !selectedEllipseSection || !!state.pendingChanges.length
                  || draft.entities.length >= 64 || draft.constraints.length >= 128}
                  onClick={() => selectedEllipseSection && void solveDraft(undefined, { ...selectedEllipseSection,
                    constraint_id: `constraint_${crypto.randomUUID().replaceAll("-", "")}`,
                    entity_id: `section_${crypto.randomUUID().replaceAll("-", "")}` })}>椭圆交线</button>
              </div>
              {topologySelection && !selectedFaceFrame && !selectedSection && !selectedLineSection && <p className="warning-text">仅接受当前修订中唯一、可选的平面面；边、曲面和过期引用不能创建草图基准。</p>}
              {selectedDefinition?.kind === "reference" && <p className="warning-text">参考包络没有可编辑的制造零件局部坐标。</p>}
            </div>
            <label className="stacked-label">局部基准面
              <select aria-label="草图局部基准面" disabled={!editable}
                value={draft.datum_definition_id && draft.datum_id ? `${draft.datum_definition_id}|${draft.datum_id}` : ""}
                onChange={(event) => {
                  const selected = planeDatums.find((item) => item.key === event.target.value);
                  updateDraft((sketch) => ({ ...sketch, datum_definition_id: selected?.definition.definition_id ?? null,
                    datum_id: selected?.datum.datum_id ?? null, origin: [0, 0, 0] }));
                }}>
                <option value="">全局标准基准</option>
                {planeDatums.map(({ definition, datum, key }) => <option key={key} value={key} disabled={datum.status !== "valid"}>
                  {definition.name} · {datum.name}{datum.status !== "valid" ? " · 失效，需重选" : ""}
                </option>)}
              </select>
            </label>
            <div className="sketch-settings-grid">
              <label className="stacked-label">草图名称<input aria-label="草图名称" maxLength={100} disabled={!editable}
                value={draft.name} onChange={(event) => updateDraft((sketch) => ({ ...sketch, name: event.target.value }))} /></label>
              <label className="stacked-label">基准面<select aria-label="草图平面" disabled={!editable} value={draft.plane}
                onChange={(event) => updateDraft((sketch) => ({ ...sketch, plane: event.target.value as Sketch["plane"] }))}>
                <option value="XY">XY</option><option value="XZ">XZ</option><option value="YZ">YZ</option>
              </select></label>
              <div className="sketch-origin-fields">{draft.origin.map((value, axis) => <SketchNumberField key={axis}
                label={`${draft.datum_id ? "基准内偏移" : "草图原点"} ${["X", "Y", "Z"][axis]}`} value={value} disabled={!editable}
                onChange={(next) => updateDraft((sketch) => { const origin: [number, number, number] = [...sketch.origin]; origin[axis] = next; return { ...sketch, origin }; })} />)}</div>
            </div>
            {draft.datum_id && <p className="muted small">该平面随“{planeDatums.find((item) => item.definition.definition_id === draft.datum_definition_id && item.datum.datum_id === draft.datum_id)?.datum.name ?? draft.datum_id}”的局部位姿变换；使用此草图的特征必须归属同一零件定义。</p>}
            <div className="sketch-add-buttons">
              <button type="button" className="secondary" disabled={!editable || draft.entities.length >= 64} onClick={() => addEntity("point")}>添加参考点</button>
              <button type="button" className="secondary" disabled={!editable || draft.entities.length >= 64} onClick={() => addEntity("line")}>添加直线</button>
              <button type="button" className="secondary" disabled={!editable || draft.entities.length >= 64} onClick={() => addEntity("arc")}>添加圆弧</button>
              <button type="button" className="secondary" disabled={!editable || draft.entities.length >= 64} onClick={() => addEntity("circle")}>添加圆</button>
              <button type="button" className="secondary" disabled={!editable || draft.entities.length >= 64} onClick={() => addEntity("ellipse")}>添加椭圆</button>
              <button type="button" className="secondary" disabled={!editable || draft.entities.length >= 64} onClick={() => addEntity("spline")}>添加周期样条</button>
            </div>
            <div className="sketch-entity-list">{draft.entities.map((entity, index) => {
              const label = `${entity.type === "point" ? "参考点" : entity.type === "line" ? "直线" : entity.type === "arc" ? "圆弧" : entity.type === "ellipse" ? "椭圆" : entity.type === "spline" ? "周期样条" : "圆"} ${index + 1}`;
              return <article className={`sketch-item${selectedEntities.includes(entity.entity_id) ? " selected" : ""}`} key={entity.entity_id}>
                <header><button type="button" className="text-button" aria-pressed={selectedEntities.includes(entity.entity_id)}
                  onClick={() => setSelectedEntities([entity.entity_id])}>{label}</button><button type="button" className="text-button" aria-label={`删除${label}`}
                  disabled={!editable} onClick={() => removeEntity(entity.entity_id)}>删除</button></header>
                <div className="sketch-coordinate-grid" title={isProjectedEntity(draft, entity.entity_id) ? projectionLockedMessage : undefined}>{coordinates(entity, label)}</div>
                <label className="check-label"><input type="checkbox" aria-label={`${label} 构造几何`} disabled={!editable || entity.type === "point"}
                  checked={entity.construction} onChange={(event) => updateEntity(entity.entity_id,
                    (current) => current.type === "point" ? current : ({ ...current, construction: event.target.checked }))} />{entity.type === "point" ? "参考点不生成轮廓" : "构造几何"}</label>
              </article>;
            })}</div>
          </section>
          <section className="sketch-editor-section">
            <div className="sketch-editor-section-title"><strong>几何与尺寸约束</strong><span>{draft.constraints.length} / 128</span></div>
            <div className="sketch-constraint-list" ref={constraintList}>{draft.constraints.map((constraint, index) => {
              if (isModelDerivedConstraint(constraint)) return null;
              const label = `约束 ${index + 1}`;
              const binding = namedParameterDraft(project, state.pendingChanges).bindings.find((binding) => binding.target === "sketch_constraint"
                && binding.target_id === draft.sketch_id && binding.field === constraint.constraint_id);
              if ((constraint.kind === "linear_pattern" || constraint.kind === "circular_pattern" || constraint.kind === "rectangular_pattern") && constraint.pattern) return <article
                className={`sketch-item${selectedConstraint === constraint.constraint_id ? " selected" : ""}`} key={constraint.constraint_id} data-constraint-id={constraint.constraint_id}>
                <header><strong>{label} · {sketchConstraintNames[constraint.kind]}</strong><button type="button" className="text-button" aria-label={`删除${label}`} disabled={!editable}
                  onClick={() => updateDraft((sketch) => ({ ...sketch, constraints: sketch.constraints.filter((item) => item.constraint_id !== constraint.constraint_id) }))}>删除</button></header>
                <button type="button" className="text-button" onClick={() => { setSelectedEntities(constraint.entity_ids.slice(0, constraint.pattern!.source_count)); setSelectedConstraint(constraint.constraint_id); }}>选择源实体</button>
                <SketchPatternFields constraint={constraint} label={label} disabled={!editable} onApply={(count, point, angle, rows) => {
                  const result = constraint.kind === "circular_pattern" ? resizeCircularSketchPattern(draft, constraint.constraint_id, count, point, angle)
                    : constraint.kind === "rectangular_pattern" ? resizeRectangularSketchPattern(draft, constraint.constraint_id, count, rows, point)
                    : resizeLinearSketchPattern(draft, constraint.constraint_id, count, point);
                  if ("error" in result) { setLocalError(result.error); return; }
                  if (result.removedEntityIds.length && !window.confirm(`减少数量会删除 ${result.removedEntityIds.length} 个副本，并移除 ${result.removedConstraintIds.length} 个关联约束。继续？`)) return;
                  updateDraft(() => result.sketch); setSelectedEntities(result.copiedIds); setSelectedConstraint(constraint.constraint_id);
                }} />
              </article>;
              const supportedKinds = (Object.keys(sketchConstraintNames) as SketchConstraintKind[]).filter((kind) => kind !== "model_projection" && kind !== "model_section" && kind !== "linear_pattern" && kind !== "circular_pattern" && kind !== "rectangular_pattern").filter((kind) => kind === "symmetry"
                ? draft.entities.some((basis) => ["point", "line"].includes(basis.type)
                  && (draft.entities.filter((entity) => entity !== basis).length >= 2
                    || draft.entities.some((entity) => entity !== basis && ["line", "arc"].includes(entity.type))))
                : kind === "tangent" ? hasTangentPair(draft.entities)
                : kind === "offset" ? draft.entities.some((entity) => ["line", "arc", "circle"].includes(entity.type)
                  && draft.entities.some((other) => other !== entity && other.type === entity.type))
                : draft.entities.filter((entity) => constraintEntityTypes(kind).includes(entity.type)).length
                  >= constraintEntityCount(kind)
                  && (!pointCurveConstraints.has(kind) || (draft.entities.some((entity) => entity.type === "point")
                    && draft.entities.some((entity) => entity.type !== "point" && constraintEntityTypes(kind).includes(entity.type)))));
              return <article className={`sketch-item${selectedConstraint === constraint.constraint_id ? " selected" : ""}`} key={constraint.constraint_id}
                data-constraint-id={constraint.constraint_id} title={binding ? `命名参数：${binding.expression}；请先在命名参数中移除绑定` : undefined}>
                <fieldset className="bound-constraint" disabled={!!binding}>
                <header><strong>{label}</strong><button type="button" className="text-button" aria-label={`删除${label}`} disabled={!editable}
                  onClick={() => updateDraft((sketch) => ({ ...sketch,
                    constraints: sketch.constraints.filter((item) => item.constraint_id !== constraint.constraint_id) }))}>删除</button></header>
                <label className="stacked-label">{label} 类型<select aria-label={`${label} 类型`} disabled={!editable}
                  value={constraint.kind} onChange={(event) => changeConstraintKind(constraint, event.target.value as SketchConstraintKind)}>
                  {supportedKinds.map((kind) => <option key={kind} value={kind}>{sketchConstraintNames[kind]}</option>)}
                </select></label>
                {referenceConstraints.has(constraint.kind) && <label className="stacked-label">{label} 模式<select aria-label={`${label} 模式`}
                  disabled={!editable} value={constraint.driving ? "driving" : "reference"}
                  onChange={(event) => changeConstraintMode(constraint, event.target.value === "driving")}>
                  <option value="driving">驱动尺寸</option><option value="reference">参考尺寸（只读实测）</option>
                </select></label>}
                {constraint.kind === "midpoint" && <small>直线中点或圆弧扫角中点；圆弧不取弦中点。</small>}
                {constraint.kind === "point_on_line" && <small>无限支撑线包含延长线；沿线位置仍可移动。</small>}
                {constraint.kind === "concentric" && <small>圆心重合，不约束两条曲线的半径相等。</small>}
                {constraint.kind === "diameter" && <small>圆弧取支撑圆直径；半径与直径切换保留同一尺寸。</small>}
                {constraint.kind === "symmetry" && <small>前两锚点关于第三参考点中心或直线的无限支撑轴对称。圆取圆心，半径保持独立；点 / 圆的锚点参数忽略。</small>}
                {(constraint.kind === "horizontal_distance" || constraint.kind === "vertical_distance") && <small>
                  A=实体 1，B=实体 2；{constraint.kind === "horizontal_distance" ? "ΔX=Bx−Ax，向右" : "ΔY=By−Ay，向上"}为正，允许 0 和负值。
                </small>}
                {constraint.entity_ids.map((entityId, slot) => {
                  const otherId = constraint.entity_ids[slot === 0 ? 1 : 0];
                  const other = draft.entities.find((entity) => entity.entity_id === otherId);
                  const options = draft.entities.filter((entity) => constraintEntityTypes(constraint.kind, slot).includes(entity.type))
                    .filter((entity) => (constraint.kind === "symmetry"
                      ? slot === 2 ? !constraint.entity_ids.slice(0, 2).includes(entity.entity_id)
                        : entity.entity_id !== constraint.entity_ids[2] && (entity.entity_id !== otherId || ["line", "arc"].includes(entity.type))
                      : !constraint.entity_ids.some((id, index) => index !== slot && id === entity.entity_id))
                    && (constraint.kind !== "tangent" || !other || tangentPairSupported([entity.type, other.type]))
                    && (constraint.kind !== "offset" || !other || entity.type === other.type)
                    && (!pointCurveConstraints.has(constraint.kind) || (entity.type === "point") !== (other?.type === "point")));
                  const role = constraint.kind === "symmetry" ? ["A 锚点", "B 锚点", "对称中心 / 轴"][slot] : `实体 ${slot + 1}`;
                  return <label className="stacked-label" key={slot}>{label} {role}<select aria-label={`${label} ${role}`}
                    disabled={!editable} value={entityId} onChange={(event) => changeConstraint(constraint.constraint_id, (current) => {
                      const ids = [...current.entity_ids]; ids[slot] = event.target.value; return { ...current, entity_ids: ids };
                    })}>
                    {constraint.kind === "symmetry" && <option value="">请选择{slot === 2 ? "中心 / 轴" : "锚点"}</option>}
                    {options.map((entity) => <option key={entity.entity_id} value={entity.entity_id}>
                      {entity.type === "point" ? "参考点" : entity.type === "line" ? "直线" : entity.type === "arc" ? "圆弧" : constraint.kind === "symmetry" ? "圆心" : "圆"} {draft.entities.indexOf(entity) + 1}
                    </option>)}
                  </select></label>;
                })}
                {!constraint.driving && <label className="stacked-label">{label} 参考实测
                  <input aria-label={`${label} 参考实测`} readOnly value={(() => {
                    const measured = currentPreview?.report.reference_dimensions.find((item) => item.constraint_id === constraint.constraint_id && item.kind === constraint.kind);
                    return measured ? `${Number(measured.value.toPrecision(8))}${["angle", "orientation", "arc_angle"].includes(constraint.kind) ? "°" : " mm"}` : "未求解";
                  })()} />
                  <small>REF：由当前求解结果测量，不改变几何或自由度。</small>
                </label>}
                {constraint.driving && valueConstraints.has(constraint.kind) && <SketchNumberField label={`${label} 数值${["angle", "orientation", "arc_angle"].includes(constraint.kind) ? "（°）" : "（mm）"}`}
                  value={constraint.value ?? Number.NaN} disabled={!editable}
                  min={["length", "distance", "radius", "diameter"].includes(constraint.kind) ? 0.000001 : constraint.kind === "fixed_point" ? 0 : undefined}
                  max={constraint.kind === "fixed_point" ? 1 : ["angle", "orientation", "arc_angle"].includes(constraint.kind) ? 360 : undefined}
                  onChange={(value) => changeConstraint(constraint.constraint_id, (current) => ({ ...current, value }))} />}
                {(distanceConstraints.has(constraint.kind) || constraint.kind === "symmetry") && <div className="sketch-origin-fields">{([0, 1] as const).map((slot) =>
                  <SketchNumberField key={slot} label={`${label} 实体位置 ${slot + 1}（0–1）`}
                    value={constraint.positions?.[slot] ?? (slot === 0 ? 1 : 0)} disabled={!editable} min={0} max={1}
                    onChange={(value) => changeConstraint(constraint.constraint_id, (current) => {
                      const positions: [number, number] = current.positions ? [...current.positions] : [1, 0];
                      positions[slot] = value; return { ...current, positions };
                    })} />)}</div>}
                </fieldset>
              </article>;
            })}</div>
            <button type="button" className="secondary" disabled={!editable || draft.constraints.length >= 128}
              onClick={addConstraint}>添加约束</button>

          </section>
        </div> : null}
        {localError && <p className="warning-text" role="alert">{localError}</p>}
        {!canWrite && <p className="muted small">当前项目权限为只读。</p>}
      </div>
      <footer><span>{pendingForDraft ? `草图修改暂存于 v${state.pendingBaseVersion}，点击顶部“保存版本”后重算。`
        : stale ? "草图所属版本已变化，需要重新选择后编辑。"
          : sourceSketch ? `草图基于 v${baseVersion}；提交前会验证实体、约束和 CAD 重算。`
            : "新草图至少需要一个实体；保存版本时执行真实 CAD 求解。"}</span>
        <button type="button" className="secondary" onClick={close}>关闭</button>
        {draft && <button className="primary" disabled={!editable || !dirty || baseVersion !== project.current_version}
          aria-label="暂存草图修改">暂存草图</button>}
      </footer>
    </form>
  </Modal>;
}
function ParameterInputs({
  descriptors,
  values,
  onChange,
  bindings = {},
}: {
  descriptors: ParameterField[];
  values: Record<string, number | string | boolean | string[] | null>;
  onChange: (key: string, value: string | number | boolean | string[] | null) => void;
  bindings?: Record<string, string>;
}) {
  return (
    <div className="parameter-fields">
      {descriptors.map((f) => (
        <label className="parameter-field" key={f.key} title={bindings[f.key] ? `命名参数：${bindings[f.key]}；请在命名参数中修改或移除绑定` : undefined}>
          <span>{f.label}</span>
          <div>
            {f.options ? (
              <select
                disabled={!!bindings[f.key]}
                aria-label={f.label}
                value={String(values[f.key])}
                onChange={(e) => onChange(f.key,
                  typeof values[f.key] === "boolean" ? e.target.value === "true" : e.target.value)}
              >
                {f.choices && <option value="">选择…</option>}
                {f.options.map((o) => (
                  <option key={o} value={o}>
                    {f.optionLabels?.[o] ?? (o === "front"
                      ? "前壁"
                      : o === "back"
                        ? "后壁"
                        : o.toUpperCase())}
                  </option>
                ))}
              </select>
            ) : f.format === "text" ? (
              <input type="text" aria-label={f.label} disabled={!!bindings[f.key]} value={String(values[f.key] ?? "")}
                onChange={(event) => onChange(f.key, event.target.value)} />
            ) : f.format === "id-list" ? (
              <input type="text" aria-label={f.label} disabled={!!bindings[f.key]} value={Array.isArray(values[f.key]) ? (values[f.key] as string[]).join(", ") : ""}
                onChange={(event) => onChange(f.key, event.target.value.split(",").map((value) => value.trim()).filter(Boolean))} />
            ) : f.format === "optional-number" ? (
              <>
                <input type="number" aria-label={f.label} step="any" disabled={!!bindings[f.key]}
                  value={typeof values[f.key] === "number" ? String(values[f.key]) : ""}
                  onChange={(event) => onChange(f.key, event.target.value === "" ? null : Number(event.target.value))} />
                <em>{f.unit}</em>
              </>
            ) : (
              <>
                <input
                  aria-label={f.label}
                  disabled={!!bindings[f.key]}
                  required
                  type="number"
                  step="any"
                  value={
                    Number.isFinite(Number(values[f.key]))
                      ? String(values[f.key])
                      : ""
                  }
                  onChange={(e) =>
                    onChange(
                      f.key,
                      e.target.value === "" ? "" : Number(e.target.value),
                    )
                  }
                />
                <em>{f.unit}</em>
              </>
            )}
          </div>
        </label>
      ))}
    </div>
  );
}
function FeatureOrderDialog({ onClose, disabled }: { onClose: () => void; disabled: boolean }) {
  const state = useDesign(), project = state.project!;
  const [features, setFeatures] = useState(() => stagedFeatureOrder(project.features, state.pendingChanges));
  const originalRollback = stagedRollbackPosition(project, state.pendingChanges);
  const [rollback, setRollback] = useState(originalRollback);
  const blocked = state.pendingChanges.some((change) => change.tool === "create_feature" || change.tool === "delete_feature");
  const original = stagedFeatureOrder(project.features, state.pendingChanges);
  const dirty = features.some((feature, index) => feature.feature_id !== original[index]?.feature_id);
  function move(index: number, offset: number) {
    const next = [...features];
    [next[index], next[index + offset]] = [next[index + offset], next[index]];
    setFeatures(next);
  }
  return <Modal title="特征顺序" onClose={onClose}>
    <form onSubmit={async (event) => {
      event.preventDefault();
      const result = await state.tool("set_feature_order", { feature_ids: features.map((feature) => feature.feature_id) }, "调整特征顺序");
      if (result !== undefined) onClose();
    }}>
      <div className="modal-content">
        {blocked && <p className="warning-text">请先保存新增或删除的特征。</p>}
        <label className="stacked-label">回滚位置
          <select aria-label="回滚位置" value={rollback ?? ""} disabled={disabled || blocked || dirty} onChange={(event) => setRollback(event.target.value || null)}>
            <option value="">末尾</option>
            {features.map((feature) => <option key={feature.feature_id} value={feature.feature_id}>{feature.name}之前</option>)}
          </select>
        </label>
        <ol className="feature-order-list">
          {features.map((feature, index) => <li key={feature.feature_id}>
            <span>{feature.name}{stagedFeatureSuppression(feature, state.pendingChanges) && <small>已抑制</small>}</span>
            <button type="button" className="text-button" aria-label={`上移 ${feature.name}`}
              disabled={disabled || blocked || rollback !== originalRollback || index === 0} onClick={() => move(index, -1)}>上移</button>
            <button type="button" className="text-button" aria-label={`下移 ${feature.name}`}
              disabled={disabled || blocked || rollback !== originalRollback || index === features.length - 1} onClick={() => move(index, 1)}>下移</button>
          </li>)}
        </ol>
      </div>
      <footer>
        <button type="button" className="text-button" onClick={onClose}>取消</button>
        <button type="button" className="secondary" disabled={rollback === originalRollback || blocked || disabled} onClick={async () => {
          const result = await state.tool("set_rollback_position", { before_feature_id: rollback }, "调整回滚位置");
          if (result !== undefined) onClose();
        }}>暂存回滚位置</button>
        <button className="primary" disabled={!dirty || blocked || disabled}>暂存顺序</button>
      </footer>
    </form>
  </Modal>;
}
function FeatureEditor({ feature, disabled }: { feature: Feature; disabled: boolean }) {
  const pendingChanges = useDesign((s) => s.pendingChanges);
  const suppressed = stagedFeatureSuppression(feature, pendingChanges);
  const pendingParameters = pendingChanges.filter((change) => change.tool === "update_feature_parameters"
    && change.arguments.feature_id === feature.feature_id);
  const pendingKey = JSON.stringify(pendingParameters.map((change) => change.arguments.parameters));
  const stagedParameters = useMemo(() => {
    const parameters = { ...feature.parameters };
    for (const change of pendingParameters)
      Object.assign(parameters, change.arguments.parameters);
    return parameters;
  }, [feature, pendingKey]);
  const [draft, setDraft] = useState<Record<string, number | string | boolean | string[] | null>>(stagedParameters);
  const [confirm, setConfirm] = useState(false);
  const [queued, setQueued] = useState(false);
  const busy = useDesign((s) => s.busy),
    tool = useDesign((s) => s.tool),
    project = useDesign((s) => s.project);
  useEffect(() => {
    setDraft(stagedParameters);
    setConfirm(false);
    setQueued(false);
  }, [feature, stagedParameters]);
  const dirty = JSON.stringify(draft) !== JSON.stringify(feature.parameters);
  const parameterNames = Object.keys(feature.parameters);
  const lockedCount = parameterNames.filter((name) => project?.locked_parameters.includes(`${feature.feature_id}.${name}`)).length;
  const fullyLocked = parameterNames.length > 0 && lockedCount === parameterNames.length;
  async function submit(e: FormEvent) {
    e.preventDefault();
    const result = await tool(
      "update_feature_parameters",
      { feature_id: feature.feature_id, parameters: draft },
      `修改 ${feature.name}`,
    );
    if (result && typeof result === "object" && "pending" in result) setQueued(true);
  }
  const dependents =
    project?.features.filter((f) =>
      f.depends_on.includes(feature.feature_id),
    ) ?? [];
  const ownerDefinition = project?.part_definitions.find((part) => part.source_part_id
    && feature.depends_on.includes(part.source_part_id));
  const sources = project ? currentHistorySources(project, pendingChanges) : null;
  const localDatums = ownerDefinition?.datums.filter((datum) => datum.status === "valid"
    && sources?.instances.some((instance) => instance.definition_id === ownerDefinition.definition_id)
    && (!datum.topology_source || !datum.topology_source.topology_origin && datum.topology_source.design_version === project?.current_version)) ?? [];
  const patternMode = String(draft.mode ?? feature.parameters.mode ?? "linear");
  const descriptors = (fields[feature.type] || []).filter((descriptor) =>
    !(["revolve", "sweep", "loft"].includes(feature.type) && descriptor.key === "target_feature_id"
      && draft.operation !== "cut")
    && !(descriptor.key === "channel_group_id" && ["revolve", "sweep", "loft"].includes(feature.type)
      && draft.operation !== "cut")
    && !(descriptor.key.startsWith("channel_") && descriptor.key !== "channel_group_id" && !draft.channel_group_id)
    && !(["revolve", "sweep", "loft"].includes(feature.type) && descriptor.key.startsWith("channel_")
      && draft.operation !== "cut")
    && !(["fillet", "chamfer"].includes(feature.type) && descriptor.key === "edge_set")).map((descriptor) => ({
    ...descriptor,
    options: descriptor.choices === "features"
      ? sources?.features.map((item) => item.feature_id)
      : descriptor.choices === "sketches" ? sources?.sketches.map((item) => item.sketch_id)
        : descriptor.choices === "datums" ? localDatums.filter((item) => patternMode === "rectangular" ? item.kind === "plane" : item.kind === "axis").map((item) => item.datum_id)
          : descriptor.choices === "axisDatums" ? localDatums.filter((item) => item.kind === "axis").map((item) => item.datum_id)
            : descriptor.choices === "planeDatums" ? localDatums.filter((item) => item.kind === "plane").map((item) => item.datum_id)
              : descriptor.options,
    optionLabels: descriptor.choices === "datums" || descriptor.choices === "axisDatums" || descriptor.choices === "planeDatums"
      ? Object.fromEntries(localDatums.map((item) => [item.datum_id, item.name])) : descriptor.optionLabels,
  }));
  return (
    <>
      <div className="inspector-feature">
        <span className="feature-type">
          {featureNames[feature.type] || feature.type}
        </span>
        <h2>{feature.name}</h2>
        <span className="mono feature-id">{feature.feature_id}</span>
        <button type="button" className="text-button" disabled={disabled} aria-pressed={suppressed}
          aria-label={`${suppressed ? "恢复" : "抑制"} ${feature.name}`}
          onClick={() => void tool("set_feature_suppression", { feature_id: feature.feature_id, suppressed: !suppressed },
            `${suppressed ? "恢复" : "抑制"} ${feature.name}`)}>{suppressed ? "恢复特征" : "抑制特征"}</button>
        {feature.target_definition_id && <p className="muted small">
          目标零件：{project?.part_definitions.find((part) => part.definition_id === feature.target_definition_id)?.name ?? feature.target_definition_id} · 局部坐标
        </p>}
      </div>
      <form onSubmit={submit}>
        <div className="section-label">
          几何参数 <span>毫米 · mm</span>
        </div>
        <ParameterInputs
          descriptors={descriptors}
          values={draft}
          bindings={Object.fromEntries((project ? namedParameterDraft(project, pendingChanges).bindings : [])
            .filter((binding) => binding.target === "feature" && binding.target_id === feature.feature_id)
            .map((binding) => [binding.field, binding.expression]))}
          onChange={(k, v) => {
            setQueued(false);
            setDraft((current) => ({ ...current, [k]: v,
              ...(feature.type === "pattern" && k === "mode" ? { datum_id: "" } : {}),
              ...(["revolve", "sweep", "loft"].includes(feature.type) && k === "operation" && v === "add"
                ? { target_feature_id: "", channel_group_id: "", channel_port_id: "",
                  channel_expected_port_count: null, channel_bore_diameter_target_mm: null,
                  channel_seat_diameter_target_mm: null, channel_seat_length_target_mm: null } : {}),
              ...(k === "channel_group_id" && v === ""
                ? { channel_port_id: "", channel_expected_port_count: null, channel_bore_diameter_target_mm: null,
                  channel_seat_diameter_target_mm: null, channel_seat_length_target_mm: null } : {}) }));
          }}
        />
        <div className="parameter-action">
          <button className="primary" disabled={!dirty || !!busy || queued}>
            <RotateCcw size={14} />
            {queued ? "已加入待保存修改" : "暂存参数修改"}
          </button>
          {dirty && (
            <button
              type="button"
              className="text-button"
              onClick={() => setDraft(feature.parameters)}
            >
              还原
            </button>
          )}
          <button
            type="button"
            className="text-button parameter-lock"
            aria-label={fullyLocked ? `解锁 ${feature.name} 的参数` : `锁定 ${feature.name} 的参数`}
            disabled={!!busy}
            aria-pressed={fullyLocked}
            onClick={() => void tool("set_parameter_locks", {
              feature_id: feature.feature_id,
              parameters: parameterNames,
              locked: !fullyLocked,
            }, fullyLocked ? "解锁参数" : "锁定参数")}
          >
            <ShieldCheck size={13} />
            {fullyLocked ? "解锁本特征参数" : `锁定本特征参数${lockedCount ? `（${lockedCount}/${parameterNames.length}）` : ""}`}
          </button>
        </div>
      </form>
      <div className="inspector-section">
        <div className="section-label">依赖与状态</div>
        <p className="dependency">
          <GitBranch size={13} />
          {feature.depends_on.length
            ? feature.depends_on
                .map(
                  (id) =>
                    project?.features.find((f) => f.feature_id === id)?.name ||
                    id,
                )
                .join("、")
            : "基础特征 · 无上游依赖"}
        </p>
        <div className="inline-status">
          <span className="status-dot" />
          {sources && !sources.features.some((item) => item.feature_id === feature.feature_id) && !suppressed ? "未参与"
            : suppressed !== feature.suppressed ? suppressed ? "待抑制" : "待恢复"
            : feature.suppressed ? "已抑制" : feature.status === "success" ||
          feature.status === "valid" ||
          feature.status === "generated"
            ? "已生成"
            : feature.status}{" "}
          <span>v{project?.current_version}</span>
        </div>
        {["boss", "rib", "opening"].includes(feature.type) && (
          <p className="small muted">
            已融合或切入下壳，选择时高亮所属实体。显示与隐藏请操作下壳。
          </p>
        )}
        {feature.diagnostics.map((d, i) => (
          <p className="warning-text" key={i}>
            {d}
          </p>
        ))}
      </div>
      <div className="inspector-section">
        <div className="section-label">关联检查</div>
        <CheckList
          checks={
            project?.checks.filter((c) =>
              c.feature_ids.includes(feature.feature_id),
            ) ?? []
          }
          compact
        />
      </div>
      {feature.type !== "shell" && (
        <div className="delete-feature">
          {confirm ? (
            <>
              <p>删除会加入待保存修改；保存版本后才会生效。</p>
              <button
                className="danger"
                disabled={!!busy}
                onClick={() =>
                  void tool(
                    "delete_feature",
                    { feature_id: feature.feature_id, confirm: true },
                    `删除 ${feature.name}`,
                  )
                }
              >
                确认删除
              </button>
              <button className="text-button" onClick={() => setConfirm(false)}>
                取消
              </button>
            </>
          ) : (
            <button
              className="text-button danger-text"
              disabled={!!busy || dependents.length > 0}
              title={dependents.length ? "请先删除依赖此特征的结构" : ""}
              onClick={() => setConfirm(true)}
            >
              <Trash2 size={13} />
              删除特征
            </button>
          )}
        </div>
      )}
    </>
  );
}
function CheckList({
  checks,
  compact = false,
}: {
  checks: Check[];
  compact?: boolean;
}) {
  const select = useDesign((s) => s.select);
  if (!checks.length)
    return <p className="muted small">当前没有关联检查记录。</p>;
  return (
    <div className={`check-list ${compact ? "compact" : ""}`}>
      {checks.map((c, i) => (
        <div className={`check-item ${c.status}`} key={`${c.rule_id}-${i}`}>
          <div className="check-top">
            {c.status === "pass" ? (
              <CircleCheck size={14} />
            ) : c.status === "fail" ? (
              <TriangleAlert size={14} />
            ) : (
              <CircleHelp size={14} />
            )}
            <span>
              {c.status === "pass"
                ? "通过"
                : c.status === "fail"
                  ? "需修改"
                  : "未验证"}
            </span>
            <em>
              {c.category === "geometry"
                ? "几何"
                : c.category === "empirical_dfm"
                  ? "经验规则"
                  : "物理仿真"}
            </em>
          </div>
          <p>{c.message}</p>
          {!compact && <small className="mono">{c.rule_id}</small>}
          {c.suggestion && c.status !== "pass" && <small>{c.suggestion}</small>}
          {c.status === "fail" && c.feature_ids.length > 0 && (
            <button
              className="text-button"
              onClick={() => select(c.feature_ids[0])}
            >
              定位相关特征 <ChevronRight size={12} />
            </button>
          )}
        </div>
      ))}
    </div>
  );
}
function SpecDialog({ onClose }: { onClose: () => void }) {
  const project = useDesign((s) => s.project)!;
  const busy = useDesign((s) => s.busy),
    tool = useDesign((s) => s.tool);
  const [draft, setDraft] = useState(project.spec);
  const [bendDataDraft, setBendDataDraft] = useState(() => {
    const source = project.spec.sheet_metal_bend_data;
    return {
      material_grade: source?.material_grade ?? "",
      thickness_mm: source?.thickness_mm.toString() ?? "",
      inside_radius_mm: source?.inside_radius_mm.toString() ?? "",
      k_factor: source?.k_factor.toString() ?? "",
      source_title: source?.source_title ?? "",
      source_revision: source?.source_revision ?? "",
      source_url: source?.source_url ?? "",
      retrieved_on: source?.retrieved_on ?? "",
    };
  });
  const [bendDataError, setBendDataError] = useState("");
  const [fdmDraft, setFdmDraft] = useState(() => {
    const settings = project.spec.fdm_print;
    return {
      orientation: settings.orientation,
      length: settings.build_volume_mm?.length.toString() ?? "",
      width: settings.build_volume_mm?.width.toString() ?? "",
      height: settings.build_volume_mm?.height.toString() ?? "",
      minimum_wall_thickness_mm: settings.minimum_wall_thickness_mm?.toString() ?? "",
      minimum_feature_size_mm: settings.minimum_feature_size_mm?.toString() ?? "",
      max_overhang_from_vertical_degrees: settings.max_overhang_from_vertical_degrees?.toString() ?? "",
    };
  });
  const [fdmDataError, setFdmDataError] = useState("");
  const processOptions = project.features.some((feature) => feature.type === "stock")
    ? ["cnc"]
    : project.features.some((feature) => feature.type === "sheet_blank")
      ? ["sheet_metal"]
    : project.features.some((feature) => feature.type === "shell")
      ? ["injection_molding", "fdm", "unspecified"]
      : project.template_id === "blank" && project.step_imports.length === 0
        ? ["injection_molding", "cnc", "sheet_metal", "fdm", "unspecified"]
        : [project.spec.process];
  const values = {
    ...draft.max_dimensions,
    wall_min: draft.wall_range.min,
    wall_max: draft.wall_range.max,
    clearance: draft.min_clearance,
  };
  const descriptors: ParameterField[] = [
    { key: "length", label: "最大外部长", unit: "mm" },
    { key: "width", label: "最大外部宽", unit: "mm" },
    { key: "height", label: "最大总高度", unit: "mm" },
    { key: "wall_min", label: "最小壁厚", unit: "mm" },
    { key: "wall_max", label: "最大壁厚", unit: "mm" },
    { key: "clearance", label: "最小器件间隙", unit: "mm" },
  ];
  function change(key: string, value: string | number | boolean | string[] | null) {
    if (value === null) return;
    if (typeof value === "boolean" || Array.isArray(value)) return;
    const n = Number(value);
    setDraft((d) =>
      ["length", "width", "height"].includes(key)
        ? { ...d, max_dimensions: { ...d.max_dimensions, [key]: n } }
        : key === "wall_min" || key === "wall_max"
          ? {
              ...d,
              wall_range: {
                ...d.wall_range,
                [key === "wall_min" ? "min" : "max"]: n,
              },
            }
          : key === "clearance"
            ? { ...d, min_clearance: n }
          : { ...d, min_clearance: n },
    );
  }
  return (
    <Modal title="设计约束与材料" onClose={onClose}>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setBendDataError("");
          setFdmDataError("");
          let bendData = draft.sheet_metal_bend_data ?? null;
          if (draft.process === "sheet_metal") {
            const hasSource = Object.values(bendDataDraft).some((value) => value.trim());
            if (hasSource) {
              const parsed = sheetMetalBendDataSchema.safeParse({
                ...bendDataDraft,
                thickness_mm: Number(bendDataDraft.thickness_mm),
                inside_radius_mm: Number(bendDataDraft.inside_radius_mm),
                k_factor: Number(bendDataDraft.k_factor),
              });
              if (!parsed.success) {
                setBendDataError("请完整填写有效的折弯数据及其来源；K 因子不会自动估算。");
                return;
              }
              bendData = parsed.data;
            } else {
              bendData = null;
            }
          }
          let fdmSettings = draft.fdm_print;
          if (draft.process === "fdm") {
            const volumeValues = [fdmDraft.length, fdmDraft.width, fdmDraft.height];
            const hasVolume = volumeValues.some((value) => value.trim());
            if (hasVolume && volumeValues.some((value) => !value.trim() || !Number.isFinite(Number(value)) || Number(value) <= 0)) {
              setFdmDataError("设备构建范围请完整填写三个正数，或全部留空。");
              return;
            }
            const parsed = fdmPrintSettingsSchema.safeParse({
              orientation: fdmDraft.orientation,
              build_volume_mm: hasVolume ? { length: Number(fdmDraft.length), width: Number(fdmDraft.width), height: Number(fdmDraft.height) } : null,
              minimum_wall_thickness_mm: fdmDraft.minimum_wall_thickness_mm.trim() ? Number(fdmDraft.minimum_wall_thickness_mm) : null,
              minimum_feature_size_mm: fdmDraft.minimum_feature_size_mm.trim() ? Number(fdmDraft.minimum_feature_size_mm) : null,
              max_overhang_from_vertical_degrees: fdmDraft.max_overhang_from_vertical_degrees.trim()
                ? Number(fdmDraft.max_overhang_from_vertical_degrees) : null,
            });
            if (!parsed.success) {
              setFdmDataError("打印阈值必须是有效的正数，悬垂角范围为 0–90°。");
              return;
            }
            fdmSettings = parsed.data;
          }
          const r = await tool(
            "update_design_spec",
            { patch: { ...draft, sheet_metal_bend_data: bendData, fdm_print: fdmSettings } },
            "更新设计约束",
          );
          if (r !== undefined) onClose();
        }}
      >
        <div className="modal-content">
          <p className="muted small">
            约束修改先暂存；保存版本时统一重建几何并重新检查。
          </p>
          <label className="stacked-label">
            制造工艺
            <select value={draft.process} onChange={(e) => setDraft((d) => ({ ...d, process: e.target.value as typeof d.process }))}>
              {processOptions.map((process) => <option key={process} value={process}>
                {process === "cnc" ? "CNC 三轴铣钻" : process === "sheet_metal" ? "钣金折弯" : process === "fdm" ? "FDM 3D 打印" : process === "injection_molding" ? "注塑" : "未指定"}
              </option>)}
            </select>
          </label>
          <label className="stacked-label">
            材料名称
            <input
              value={draft.material.name}
              required
              onChange={(e) =>
                setDraft((d) => ({
                  ...d,
                  material: { ...d.material, name: e.target.value },
                }))
              }
            />
          </label>
          <ParameterInputs
            descriptors={descriptors}
            values={values}
            onChange={change}
          />
          <div className="parameter-fields">
            {([["density_g_cm3", "材料密度", "g/cm³"], ["price_per_kg", "材料单价", "货币/kg"]] as const).map(([key, label, unit]) => (
              <label className="parameter-field" key={key}>
                <span>{label}</span>
                <div>
                  <input type="number" min="0" step="any" value={draft.material[key] ?? ""}
                    onChange={(event) => setDraft((current) => ({
                      ...current,
                      material: { ...current.material, [key]: event.target.value === "" ? null : Number(event.target.value) },
                    }))} />
                  <em>{unit}</em>
                </div>
              </label>
            ))}
          </div>
          {draft.process === "sheet_metal" && (
            <section className="parameter-fields" aria-label="钣金折弯数据来源">
              <strong>展开所用折弯数据（可选）</strong>
              <p className="muted small">填写来源中的 K 因子、材料牌号、板厚和内弯半径；缺少或不匹配时不生成可用 DXF。</p>
              {([
                ["material_grade", "来源材料牌号", "text", ""],
                ["thickness_mm", "来源板厚", "number", "mm"],
                ["inside_radius_mm", "来源内弯半径", "number", "mm"],
                ["k_factor", "K 因子", "number", ""],
                ["source_title", "资料名称", "text", ""],
                ["source_revision", "资料版本", "text", ""],
                ["source_url", "资料链接", "url", ""],
                ["retrieved_on", "获取日期", "date", ""],
              ] as const).map(([key, label, type, unit]) => (
                <label className="parameter-field" key={key}>
                  <span>{label}</span>
                  <div>
                    <input type={type} min={type === "number" ? "0" : undefined} step={type === "number" ? "any" : undefined}
                      value={bendDataDraft[key]} onChange={(event) => setBendDataDraft((current) => ({ ...current, [key]: event.target.value }))} />
                    {unit && <em>{unit}</em>}
                  </div>
                </label>
              ))}
              {bendDataError && <p role="alert" className="warning-text">{bendDataError}</p>}
            </section>
          )}
          {draft.process === "fdm" && (
            <section className="parameter-fields" aria-label="FDM 打印设置">
              <strong>打印设置</strong>
              <p className="muted small">设备包络和工艺阈值由用户提供；缺少阈值时对应检查显示未检查。</p>
              <label className="stacked-label">
                打印姿态
                <select value={fdmDraft.orientation} onChange={(event) => setFdmDraft((current) => ({
                  ...current, orientation: event.target.value as typeof current.orientation,
                }))}>
                  <option value="z_up">Z 轴朝上</option><option value="x_up">X 轴朝上</option><option value="y_up">Y 轴朝上</option>
                </select>
              </label>
              <div className="parameter-fields">
                {(["length", "width", "height"] as const).map((axis) => (
                  <label className="parameter-field" key={axis}>
                    <span>{axis === "length" ? "设备 X 构建范围" : axis === "width" ? "设备 Y 构建范围" : "设备 Z 构建范围"}</span>
                    <div><input type="number" min="0" step="any" value={fdmDraft[axis]}
                      onChange={(event) => setFdmDraft((current) => ({ ...current, [axis]: event.target.value }))} /><em>mm</em></div>
                  </label>
                ))}
                {([
                  ["minimum_wall_thickness_mm", "最小壁厚阈值", "mm"],
                  ["minimum_feature_size_mm", "最小细节阈值", "mm"],
                  ["max_overhang_from_vertical_degrees", "最大悬垂角（相对竖直）", "°"],
                ] as const).map(([key, label, unit]) => (
                  <label className="parameter-field" key={key}>
                    <span>{label}</span>
                    <div><input type="number" min="0" max={key.includes("degrees") ? "90" : undefined} step="any"
                      value={fdmDraft[key]}
                      onChange={(event) => setFdmDraft((current) => ({ ...current, [key]: event.target.value }))} /><em>{unit}</em></div>
                  </label>
                ))}
              </div>
              {fdmDataError && <p role="alert" className="warning-text">{fdmDataError}</p>}
            </section>
          )}
          <div className="notice">
            <TriangleAlert size={15} />
            <span>
              壁厚范围由用户设定，不能替代脱模、缩水、翘曲或强度验证。
            </span>
          </div>
          {draft.unknowns.length > 0 && (
            <div className="assumptions">
              <strong>尚未确认</strong>
              {draft.unknowns.map((u, i) => (
                <p key={i}>{u}</p>
              ))}
            </div>
          )}
        </div>
        <footer>
          <button type="button" className="secondary" onClick={onClose}>
            取消
          </button>
          <button className="primary" disabled={!!busy}>
            暂存约束修改
          </button>
        </footer>
      </form>
    </Modal>
  );
}
function BriefDialog({ onClose }: { onClose: () => void }) {
  const project = useDesign((s) => s.project)!;
  const busy = useDesign((s) => s.busy), tool = useDesign((s) => s.tool);
  const [requestText, setRequestText] = useState(project.design_brief?.request_text ?? "");
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const brief = project.design_brief;
  const [confirmed, setConfirmed] = useState(project.spec.confirmed_assumptions.filter((item) => brief?.assumptions.includes(item)));
  const canWrite = useDesign((s) => s.user?.is_admin) || useDesign((s) => s.projects.find((item) => item.id === project.id)?.role !== "viewer");
  return (
    <Modal title="项目需求与澄清" onClose={onClose} wide>
      <form onSubmit={async (event) => {
        event.preventDefault();
        const result = await tool("update_design_brief", {
          request_text: requestText,
          answers: Object.fromEntries(Object.entries(answers).filter(([, value]) => value.trim())),
          confirmed_assumptions: confirmed,
        }, "更新需求与澄清");
        if (result !== undefined) onClose();
      }}>
        <div className="modal-content">
          <label className="stacked-label">
            原始设计需求
            <textarea rows={5} maxLength={12000} value={requestText} onChange={(event) => setRequestText(event.target.value)} />
          </label>
          {brief ? <>
            <section className="assumptions">
              <strong>已提取条件</strong>
              {brief.extracted_requirements.length ? brief.extracted_requirements.map((item, index) => (
                <p key={`${item.category}-${index}`}>{item.category} · {item.value}</p>
              )) : <p className="muted small">尚未提取到明确条件。</p>}
            </section>
            <section className="assumptions">
              <strong>待确认问题</strong>
              {brief.clarification_questions.length ? brief.clarification_questions.map((question) => (
                <label className="stacked-label" key={question}>
                  {question}
                  <input value={answers[question] ?? ""} maxLength={1000} onChange={(event) => setAnswers((current) => ({ ...current, [question]: event.target.value }))} />
                </label>
              )) : <p className="muted small">当前澄清项已回答。</p>}
            </section>
            {brief.assumptions.length > 0 && <section className="assumptions">
              <strong>模板初始假设</strong>
              {brief.assumptions.map((assumption) => <div key={assumption}>
                <label className="check-label"><input type="checkbox" checked={confirmed.includes(assumption)} onChange={(event) => setConfirmed((current) => event.target.checked
                  ? [...current, assumption] : current.filter((item) => item !== assumption))} />明确确认此假设</label>
                <p>{assumption}</p>
              </div>)}
            </section>}
          </> : <p className="muted small">此项目还没有需求记录；保存后会生成可回答的关键澄清项。</p>}
          <p className="muted small">需求与回答会先暂存；保存版本时统一提交，不重算已有 CAD 几何。只有勾选的假设会记为用户已确认。</p>
        </div>
        <footer>
          <button type="button" className="secondary" onClick={onClose}>取消</button>
          <button className="primary" disabled={!!busy || !canWrite}>暂存需求与回答</button>
        </footer>
      </form>
    </Modal>
  );
}
function AddFeature({ onClose, topologySelection, onPickTopology }: {
  onClose: () => void; topologySelection: TopologySelection | null; onPickTopology: () => void;
}) {
  const project = useDesign((s) => s.project)!;
  const busy = useDesign((s) => s.busy),
    tool = useDesign((s) => s.tool);
  const pendingChanges = useDesign((s) => s.pendingChanges);
  const sources = currentHistorySources(project, pendingChanges);
  const orderedFeatures = stagedFeatureOrder(project.features, pendingChanges);
  const rollback = stagedRollbackPosition(project, pendingChanges);
  const insertionFeatures = rollback === null ? orderedFeatures : orderedFeatures.slice(0, orderedFeatures.findIndex((feature) => feature.feature_id === rollback) + 1);
  const targets = project.part_definitions.filter((part) => part.import_id && part.source_has_geometry);
  const selected = useDesign((s) => s.selected);
  const selectedInstanceId = selected?.startsWith("instance:") ? selected.slice(9) : null;
  const selectedInstance = project.instances.find((instance) => instance.instance_id === selectedInstanceId);
  const selectedDefinition = selectedInstance && project.part_definitions.find((part) => part.definition_id === selectedInstance.definition_id);
  const hasShell = sources.features.some((feature) => feature.type === "shell");
  const hasStock = sources.features.some((feature) => feature.type === "stock");
  const hasSheetBlank = sources.features.some((feature) => feature.type === "sheet_blank" && feature.target_definition_id === null);
  const solidRootTypes = ["extrude", "revolve", "sweep", "loft"];
  const consumedRootIds = new Set(sources.features.flatMap((feature) => feature.type === "boolean"
    ? [feature.parameters.tool_feature_id, ...(feature.parameters.operation === "split" ? [feature.parameters.target_feature_id] : [])]
    : []));
  const solidRoots = sources.features.filter((feature) => solidRootTypes.includes(feature.type)
    && feature.parameters.operation !== "cut"
    && !consumedRootIds.has(feature.feature_id)
    && feature.target_definition_id === null && feature.depends_on.length === 0);
  const bodyRoots = sources.features.filter((feature) => feature.type === "shell"
    || solidRoots.some((root) => root.feature_id === feature.feature_id));
  const hasSolidRoot = solidRoots.length > 0;
  const topologyInstance = topologySelection && project.instances.find((item) => item.instance_id === topologySelection.partId);
  const topologyDefinition = topologyInstance && project.part_definitions.find((item) => item.definition_id === topologyInstance.definition_id);
  const topologyRootId = topologyDefinition?.source_part_id ?? "";
  const topologyReference = topologySelection && project.geometry?.parts.find((item) => item.part_id === topologySelection.partId)
    ?.topology_refs.find((item) => item.reference_id === topologySelection.reference.reference_id);
  const selectedTopologyUsable = !!topologySelection && ["edge", "face"].includes(topologySelection.reference.kind)
    && topologySelection.designVersion === project.current_version && project.geometry?.design_version === project.current_version
    && topologyReference?.kind === topologySelection.reference.kind && topologyReference.selectable
    && topologyReference.fingerprint === topologySelection.reference.fingerprint
    && bodyRoots.some((feature) => feature.feature_id === topologyRootId);
  const selectedEdgeUsable = selectedTopologyUsable && topologySelection?.reference.kind === "edge";
  const selectedFaceUsable = selectedTopologyUsable && topologySelection?.reference.kind === "face";
  const selectedBodyRootId = selectedTopologyUsable ? topologyRootId
    : bodyRoots.some((feature) => feature.feature_id === selectedDefinition?.source_part_id)
      ? selectedDefinition!.source_part_id! : bodyRoots[0]?.feature_id ?? "";
  const initialTarget = selectedDefinition?.source_has_geometry ? selectedDefinition.definition_id
    : bodyRoots.length ? "" : targets[0]?.definition_id ?? "";
  const blankProject = !hasShell && sources.features.length === 0 && project.step_imports.length === 0;
  const initialType = selectedEdgeUsable ? "fillet" : selectedFaceUsable ? "hollow"
    : blankProject ? (project.spec.process === "cnc" ? "stock" : project.spec.process === "sheet_metal" ? "sheet_blank" : "extrude")
    : hasShell ? "component" : hasStock ? "pocket" : hasSheetBlank ? "flange" : "hole";
  const [type, setType] = useState(initialType);
  const [name, setName] = useState(blankProject ? (project.spec.process === "cnc" ? "矩形毛坯" : project.spec.process === "sheet_metal" ? "钣金平板" : "新建零件") : hasShell ? "新器件包络" : "新零件特征");
  const [params, setParams] = useState<Record<string, number | string | boolean | string[] | null>>(
    selectedEdgeUsable && topologySelection ? { ...defaults.fillet, target_feature_id: topologyRootId, edge_set: "selected",
      edge_reference_id: topologySelection.reference.reference_id, edge_fingerprint: topologySelection.reference.fingerprint,
      edge_part_id: topologySelection.partId, topology_design_version: topologySelection.designVersion }
      : selectedFaceUsable && topologySelection ? { ...defaults.hollow, target_feature_id: topologyRootId,
        face_reference_id: topologySelection.reference.reference_id, face_fingerprint: topologySelection.reference.fingerprint,
        face_part_id: topologySelection.partId, face_topology_design_version: topologySelection.designVersion }
      : defaults[initialType],
  );
  const [targetDefinitionId, setTargetDefinitionId] = useState(initialTarget);
  const [targetBodyRootId, setTargetBodyRootId] = useState(selectedBodyRootId);
  const [beforeFeatureId, setBeforeFeatureId] = useState(rollback ?? "");
  const [profile, setProfile] = useState<"rectangle" | "circle">("rectangle");
  const [profileSketchId, setProfileSketchId] = useState("");
  const [profilePlane, setProfilePlane] = useState<"XY" | "XZ" | "YZ">("XY");
  const [reverse, setReverse] = useState(false);
  const [profileData, setProfileData] = useState({ x: 0, y: 0, z: 0, width: 10, height: 10, radius: 3, length: 10 });
  const targetDefinition = targets.find((part) => part.definition_id === targetDefinitionId);
  const targetBodyRoot = bodyRoots.find((feature) => feature.feature_id === targetBodyRootId);
  const creatingBodyRoot = !targetDefinition && !targetBodyRoot && solidRootTypes.includes(type)
    && params.operation !== "cut";
  const sketchProfileFeature = ["extrude", "cut", "hole"].includes(type)
    && (targetDefinition !== undefined || targetBodyRoot !== undefined || creatingBodyRoot);
  const profileDefinitionId = targetDefinition?.definition_id
    ?? project.part_definitions.find((part) => part.source_part_id === targetBodyRoot?.feature_id)?.definition_id;
  const profileSketches = sources.sketches.filter((sketch) => !sketch.datum_definition_id || sketch.datum_definition_id === profileDefinitionId);
  const existingProfile = profileSketches.find((sketch) => sketch.sketch_id === profileSketchId);
  const targetCncFeature = targetDefinition?.manufacturing?.process === "cnc" && ["pocket", "counterbore"].includes(type);
  const targetSheetBlank = sources.features.find((feature) => feature.type === "sheet_blank"
    && feature.target_definition_id === targetDefinitionId);
  const targetSheetFeature = targetDefinition?.manufacturing?.process === "sheet_metal"
    && ["sheet_blank", "flange", "sheet_cutout"].includes(type);
  const shellTypes = hasShell ? Object.keys(defaults).filter((item) =>
    (item !== "boolean" || solidRoots.length > 1)
    &&
    (item !== "lid" || !sources.features.some((feature) => feature.type === "lid"))
    && (!["locator", "snap_fit"].includes(item) || sources.features.some((feature) => feature.type === "lid")),
  ) : [];
  const freeformTypes = ["extrude", "cut", "hole", "revolve", "sweep", "loft", "fillet", "chamfer", "hollow", "draft", "pattern", "mirror"];
  const availableTypes = blankProject ? (initialType === "extrude" ? ["extrude", "shell"] : [initialType])
    : hasStock ? ["pocket", "counterbore"] : hasSheetBlank ? ["flange", "sheet_cutout"]
      : hasShell || hasSolidRoot ? [...new Set([...shellTypes, ...freeformTypes])]
        .concat(targets.length ? ["extrude", "cut", "hole"] : []) : ["extrude", "cut", "hole"];
  if (blankProject && initialType === "extrude" && profileSketches.length >= 2) availableTypes.push("loft", "sweep");
  if (targets.some((part) => part.manufacturing?.process === "cnc")) availableTypes.push("pocket", "counterbore");
  if (targets.some((part) => part.manufacturing?.process === "sheet_metal"
    && !sources.features.some((feature) => feature.type === "sheet_blank" && feature.target_definition_id === part.definition_id)))
    availableTypes.push("sheet_blank");
  if (targets.some((part) => part.manufacturing?.process === "sheet_metal"
    && sources.features.some((feature) => feature.type === "sheet_blank" && feature.target_definition_id === part.definition_id)))
    availableTypes.push("flange", "sheet_cutout");
  if (solidRoots.length > 1) availableTypes.push("boolean");
  const targetDefinitionForBody = project.part_definitions.find((part) => part.source_part_id === targetBodyRootId);
  const localDatums = targetDefinitionForBody?.datums.filter((datum) => datum.status === "valid"
    && sources.instances.some((instance) => instance.definition_id === targetDefinitionForBody.definition_id)
    && (!datum.topology_source || !datum.topology_source.topology_origin && datum.topology_source.design_version === project.current_version)) ?? [];
  const patternFeatures = sources.features.filter((feature) => feature.feature_id !== targetBodyRootId
    && feature.depends_on.includes(targetBodyRootId)
    && ["boss", "rib", "opening", "extrude", "cut", "hole", "revolve", "sweep", "loft",
      "pocket", "counterbore", "sheet_cutout", "flange"].includes(feature.type));
  const patternMode = String(params.mode ?? "linear");
  const descriptors = (fields[type] || []).filter((descriptor) => {
    if (["fillet", "chamfer", "hollow", "draft", "revolve", "sweep", "loft"].includes(type)
      && descriptor.key === "target_feature_id") return false;
    if (descriptor.key === "channel_group_id" && ["revolve", "sweep", "loft"].includes(type)
      && params.operation !== "cut") return false;
    if (descriptor.key.startsWith("channel_") && descriptor.key !== "channel_group_id" && !params.channel_group_id) return false;
    if (["revolve", "sweep", "loft"].includes(type) && descriptor.key.startsWith("channel_")
      && params.operation !== "cut") return false;
    if (type === "pattern") {
      if (patternMode === "linear" && ["row_count", "row_spacing", "datum_id", "angle_degrees"].includes(descriptor.key)) return false;
      if (patternMode === "rectangular" && ["axis", "angle_degrees"].includes(descriptor.key)) return false;
      if (patternMode === "circular" && ["spacing", "axis", "row_count", "row_spacing"].includes(descriptor.key)) return false;
    }
    return true;
  }).map((descriptor) => ({
    ...descriptor,
    options: descriptor.choices === "features" ? (type === "boolean"
      ? descriptor.key === "tool_feature_id"
        ? solidRoots.filter((item) => item.feature_id !== params.target_feature_id
          && !sources.features.some((feature) => feature.feature_id !== item.feature_id && feature.depends_on.includes(item.feature_id)))
        : solidRoots
      : ["fillet", "chamfer", "hollow", "draft"].includes(type) ? bodyRoots
        : type === "pattern" ? patternFeatures : sources.features).map((item) => item.feature_id)
      : descriptor.choices === "sketches" ? sources.sketches.map((item) => item.sketch_id)
        : descriptor.choices === "datums" ? localDatums.filter((item) => patternMode === "rectangular" ? item.kind === "plane" : item.kind === "axis").map((item) => item.datum_id)
          : descriptor.choices === "axisDatums" ? localDatums.filter((item) => item.kind === "axis").map((item) => item.datum_id)
            : descriptor.choices === "planeDatums" ? localDatums.filter((item) => item.kind === "plane").map((item) => item.datum_id)
              : descriptor.options,
    optionLabels: descriptor.choices === "features" ? Object.fromEntries((type === "boolean" ? solidRoots :
      ["fillet", "chamfer", "hollow", "draft"].includes(type) ? bodyRoots
        : type === "pattern" ? patternFeatures : sources.features).map((item) => [item.feature_id, item.name]))
      : descriptor.choices === "datums" || descriptor.choices === "axisDatums" || descriptor.choices === "planeDatums"
        ? Object.fromEntries(localDatums.map((item) => [item.datum_id, item.name])) : descriptor.optionLabels,
  }));
  const bodyOperationTypes = [...solidRootTypes, "cut", "hole", "fillet", "chamfer", "hollow", "draft", "pattern", "mirror"];
  const targetSelection = targetDefinitionId ? `step:${targetDefinitionId}`
    : targetBodyRootId ? `body:${targetBodyRootId}` : "";
  const showTargetPicker = bodyOperationTypes.includes(type)
    && (bodyRoots.length > 0 || targets.length > 0 || creatingBodyRoot)
    || ["pocket", "counterbore", "sheet_blank", "flange", "sheet_cutout"].includes(type) && targets.length > 0;
  const requiredTopologyKind = ["hollow", "draft"].includes(type)
    || ["fillet", "chamfer"].includes(type) && params.edge_set === "face" ? "face"
      : ["fillet", "chamfer"].includes(type) && params.edge_set === "selected" ? "edge" : null;
  const selectedTopologyForType = requiredTopologyKind !== null && selectedTopologyUsable
    && topologySelection?.reference.kind === requiredTopologyKind;
  const topologyRequired = ["hollow", "draft"].includes(type)
    || ["fillet", "chamfer"].includes(type) && params.edge_set !== "all";
  const missingPatternSource = type === "pattern" && !String(params.target_feature_id ?? "");
  const missingPatternDatum = type === "pattern" && patternMode !== "linear" && !String(params.datum_id ?? "");
  const missingDraftDatum = type === "draft" && (!String(params.axis_datum_id ?? "") || !String(params.neutral_plane_datum_id ?? ""));
  const updateParameter = (key: string, value: string | number | boolean | string[] | null) => setParams((current) => {
    const next = { ...current, [key]: value };
    if (type === "pattern" && key === "mode") next.datum_id = "";
    if (["revolve", "sweep", "loft"].includes(type) && key === "operation" && value === "add")
      Object.assign(next, { target_feature_id: "", channel_group_id: "", channel_port_id: "",
        channel_expected_port_count: null, channel_bore_diameter_target_mm: null,
        channel_seat_diameter_target_mm: null, channel_seat_length_target_mm: null });
    if (key === "channel_group_id" && value === "")
      Object.assign(next, { channel_port_id: "", channel_expected_port_count: null,
        channel_bore_diameter_target_mm: null, channel_seat_diameter_target_mm: null,
        channel_seat_length_target_mm: null });
    if (["fillet", "chamfer"].includes(type) && key === "edge_set") Object.assign(next, {
      edge_reference_id: "", edge_fingerprint: "", edge_part_id: "", topology_design_version: 0,
      face_reference_id: "", face_fingerprint: "", face_part_id: "", face_topology_design_version: 0,
    });
    return next;
  });
  return (
    <Modal title="添加参数化特征" onClose={onClose}>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          const shell = sources.features.find((f) => f.type === "shell");
          const stock = sources.features.find((f) => f.type === "stock");
          const sheetBlank = sources.features.find((f) => f.type === "sheet_blank" && f.target_definition_id === null);
          const shellOnlyTypes = ["lid", "component", "boss", "rib", "opening", "locator", "snap_fit"];
          const bodyRoot = shellOnlyTypes.includes(type) ? shell : targetBodyRoot;
          const newRoot = !targetDefinition && !bodyRoot && solidRootTypes.includes(type) && params.operation !== "cut";
          const featureParameters = { ...params };
          const dependencies = type === "boolean"
            ? [String(params.target_feature_id ?? ""), String(params.tool_feature_id ?? "")].filter(Boolean)
            : targetDefinition || newRoot ? [] : bodyRoot ? [bodyRoot.feature_id]
            : stock ? [stock.feature_id] : sheetBlank ? [sheetBlank.feature_id] : [];
          if (["fillet", "chamfer", "hollow", "draft"].includes(type))
            featureParameters.target_feature_id = targetBodyRootId;
          if (["revolve", "sweep", "loft"].includes(type) && params.operation === "cut")
            featureParameters.target_feature_id = targetBodyRootId;
          if (["pattern", "mirror"].includes(type)) {
            const sourceFeatureId = String(params.target_feature_id ?? "");
            if (sourceFeatureId && !dependencies.includes(sourceFeatureId)) dependencies.push(sourceFeatureId);
          }
          if (featureParameters.target_feature_id && ["hollow", "draft", "revolve", "sweep", "loft"].includes(type)
            && !dependencies.includes(String(featureParameters.target_feature_id))) dependencies.push(String(featureParameters.target_feature_id));
          if (["locator", "snap_fit"].includes(type)) {
            const lid = sources.features.find((feature) => feature.type === "lid");
            if (lid) dependencies.push(lid.feature_id);
          }
          if (sketchProfileFeature && existingProfile) Object.assign(featureParameters,
            { sketch_id: existingProfile.sketch_id, length: profileData.length, reverse });
          if (sketchProfileFeature && !existingProfile) {
            const sketchId = `profile-${crypto.randomUUID().replaceAll("-", "")}`;
            const sketch = {
              sketch_id: sketchId, name: `${name}轮廓`, plane: profilePlane,
              origin: profilePlane === "XY" ? [0, 0, profileData.z]
                : profilePlane === "XZ" ? [0, profileData.z, 0] : [profileData.z, 0, 0],
              entities: profile === "circle" ? [{ entity_id: "profile-circle", type: "circle", center: [profileData.x, profileData.y], radius: profileData.radius, construction: false }] : [
                { entity_id: "profile-bottom", type: "line", start: [profileData.x, profileData.y], end: [profileData.x + profileData.width, profileData.y], construction: false },
                { entity_id: "profile-right", type: "line", start: [profileData.x + profileData.width, profileData.y], end: [profileData.x + profileData.width, profileData.y + profileData.height], construction: false },
                { entity_id: "profile-top", type: "line", start: [profileData.x + profileData.width, profileData.y + profileData.height], end: [profileData.x, profileData.y + profileData.height], construction: false },
                { entity_id: "profile-left", type: "line", start: [profileData.x, profileData.y + profileData.height], end: [profileData.x, profileData.y], construction: false },
              ], constraints: [],
            };
            const result = await tool("apply_design_changes", {
              idempotency_key: crypto.randomUUID(),
              changes: [
                { tool: "create_sketch", arguments: { sketch } },
                { tool: "create_feature", arguments: { before_feature_id: beforeFeatureId || null, feature: {
                  name, type, parameters: { ...featureParameters, sketch_id: sketchId, length: profileData.length, reverse },
                  depends_on: targetDefinition ? [] : dependencies,
                  target_definition_id: targetDefinition ? targetDefinitionId : null,
                } } },
              ],
            }, `添加 ${name}`);
            if (result !== undefined) onClose();
            return;
          }
          const result = await tool(
            "create_feature",
            {
              before_feature_id: beforeFeatureId || null,
              feature: {
                name,
                type,
                parameters: featureParameters,
                depends_on: targetSheetFeature
                  ? type === "sheet_blank" ? [] : targetSheetBlank ? [targetSheetBlank.feature_id] : []
                  : targetCncFeature ? [] : dependencies,
                ...(targetDefinition ? { target_definition_id: targetDefinitionId } : {}),
              },
            },
            `添加 ${name}`,
          );
          if (result !== undefined) onClose();
        }}
      >
        <div className="modal-content">
          <label className="stacked-label">
            插入位置
            <select aria-label="插入位置" value={beforeFeatureId} onChange={(event) => setBeforeFeatureId(event.target.value)}>
              {rollback === null && <option value="">末尾</option>}
              {insertionFeatures.map((feature) =>
                <option key={feature.feature_id} value={feature.feature_id}>{feature.name}之前</option>)}
            </select>
          </label>
          <label className="stacked-label">
            特征类型
            <select
              value={type}
              onChange={(e) => {
                const next = e.target.value;
                setType(next);
                if (["pocket", "counterbore"].includes(next)) {
                  setTargetBodyRootId("");
                  if (targetDefinition?.manufacturing?.process !== "cnc")
                    setTargetDefinitionId(targets.find((part) => part.manufacturing?.process === "cnc")?.definition_id ?? "");
                }
                if (next === "sheet_blank") {
                  setTargetBodyRootId("");
                  const eligible = targets.find((part) => part.manufacturing?.process === "sheet_metal"
                    && !sources.features.some((feature) => feature.type === "sheet_blank" && feature.target_definition_id === part.definition_id));
                  if (targetDefinition?.definition_id !== eligible?.definition_id) setTargetDefinitionId(eligible?.definition_id ?? "");
                }
                if (["flange", "sheet_cutout"].includes(next)) {
                  setTargetBodyRootId("");
                  const eligible = targets.find((part) => part.manufacturing?.process === "sheet_metal"
                    && sources.features.some((feature) => feature.type === "sheet_blank" && feature.target_definition_id === part.definition_id));
                  if (targetDefinition?.definition_id !== eligible?.definition_id) setTargetDefinitionId(eligible?.definition_id ?? "");
                }
                if (bodyOperationTypes.includes(next) && !["extrude", "cut", "hole"].includes(next) && targetDefinitionId) {
                  setTargetDefinitionId("");
                  if (bodyRoots.length) setTargetBodyRootId(bodyRoots[0].feature_id);
                }
                if (!bodyOperationTypes.includes(next) && !["pocket", "counterbore", "sheet_blank", "flange", "sheet_cutout"].includes(next)) {
                  setTargetDefinitionId("");
                  if (bodyRoots.length) setTargetBodyRootId(bodyRoots[0].feature_id);
                }
                const nextParams = { ...(defaults[next] || {}) };
                if (["fillet", "chamfer"].includes(next) && selectedEdgeUsable && topologySelection)
                  Object.assign(nextParams, { target_feature_id: topologyRootId, edge_set: "selected",
                    edge_reference_id: topologySelection.reference.reference_id,
                    edge_fingerprint: topologySelection.reference.fingerprint, edge_part_id: topologySelection.partId,
                    topology_design_version: topologySelection.designVersion });
                if (["fillet", "chamfer"].includes(next) && selectedFaceUsable && topologySelection)
                  Object.assign(nextParams, { target_feature_id: topologyRootId, edge_set: "face",
                    face_reference_id: topologySelection.reference.reference_id,
                    face_fingerprint: topologySelection.reference.fingerprint, face_part_id: topologySelection.partId,
                    face_topology_design_version: topologySelection.designVersion });
                if (["hollow", "draft"].includes(next) && selectedFaceUsable && topologySelection)
                  Object.assign(nextParams, { target_feature_id: topologyRootId,
                    face_reference_id: topologySelection.reference.reference_id,
                    face_fingerprint: topologySelection.reference.fingerprint, face_part_id: topologySelection.partId,
                    face_topology_design_version: topologySelection.designVersion });
                if (next === "boolean") Object.assign(nextParams, {
                  target_feature_id: solidRoots[0]?.feature_id ?? "", tool_feature_id: solidRoots[1]?.feature_id ?? "",
                });
                setParams(nextParams);
                setProfile(next === "hole" ? "circle" : "rectangle");
                setName(`新${featureNames[next] || "特征"}`);
              }}
            >
              {availableTypes
                .map((t) => (
                  <option key={t} value={t}>
                    {featureNames[t]}
                  </option>
                ))}
            </select>
          </label>
          {showTargetPicker && <label className="stacked-label">目标零件 / 创建独立零件
            <select value={targetSelection} onChange={(event) => {
              const value = event.target.value;
              if (value.startsWith("step:")) {
                setTargetDefinitionId(value.slice(5));
                setTargetBodyRootId("");
              } else if (value.startsWith("body:")) {
                setTargetDefinitionId("");
                setTargetBodyRootId(value.slice(5));
              } else {
                setTargetDefinitionId("");
                setTargetBodyRootId("");
              }
            }}>
              {solidRootTypes.includes(type) && params.operation !== "cut" && <option value="">新建独立零件</option>}
              {bodyOperationTypes.includes(type) && bodyRoots.map((feature) =>
                <option key={feature.feature_id} value={`body:${feature.feature_id}`}>{feature.name}</option>)}
              {targets.filter((part) => ["pocket", "counterbore"].includes(type)
                ? part.manufacturing?.process === "cnc"
                : ["sheet_blank", "flange", "sheet_cutout"].includes(type)
                  ? part.manufacturing?.process === "sheet_metal"
                    && (type === "sheet_blank"
                      ? !sources.features.some((feature) => feature.type === "sheet_blank" && feature.target_definition_id === part.definition_id)
                      : sources.features.some((feature) => feature.type === "sheet_blank" && feature.target_definition_id === part.definition_id))
                  : ["extrude", "cut", "hole"].includes(type))
                .map((part) => <option key={part.definition_id} value={`step:${part.definition_id}`}>{part.name}</option>)}
            </select>
          </label>}
          {sketchProfileFeature && <>
            <label className="stacked-label">轮廓来源
              <select aria-label="轮廓来源" value={existingProfile?.sketch_id ?? ""} onChange={(event) => setProfileSketchId(event.target.value)}>
                <option value="">新建矩形 / 圆形轮廓</option>
                {profileSketches.map((sketch) => <option key={sketch.sketch_id} value={sketch.sketch_id}>{sketch.name}</option>)}
              </select>
            </label>
            {!existingProfile && <>
            <label className="stacked-label">草图基准面
              <select value={profilePlane} onChange={(event) => setProfilePlane(event.target.value as "XY" | "XZ" | "YZ")}>
                <option value="XY">XY</option><option value="XZ">XZ</option><option value="YZ">YZ</option>
              </select>
            </label>
            <label className="stacked-label">草图轮廓
              <select value={profile} disabled={type === "hole"} onChange={(event) => setProfile(event.target.value as "rectangle" | "circle")}>
                <option value="rectangle">矩形</option><option value="circle">圆形</option>
              </select>
            </label>
            <div className="parameter-fields">
              {(["x", "y", "z"] as const).map((key) => <label className="parameter-field" key={key}><span>{key === "z" ? `${profilePlane === "XY" ? "Z" : profilePlane === "XZ" ? "Y" : "X"} 法向位置` : `局部 ${key.toUpperCase()} 位置`}</span>
                <div><input type="number" step="any" value={profileData[key]} onChange={(event) => setProfileData((value) => ({ ...value, [key]: Number(event.target.value) }))} /><em>mm</em></div></label>)}
              {profile === "circle" ? <label className="parameter-field"><span>半径</span><div><input type="number" min="0.01" step="any" value={profileData.radius} onChange={(event) => setProfileData((value) => ({ ...value, radius: Number(event.target.value) }))} /><em>mm</em></div></label> : <>
                {(["width", "height"] as const).map((key) => <label className="parameter-field" key={key}><span>{key === "width" ? "宽度" : "高度"}</span>
                  <div><input type="number" min="0.01" step="any" value={profileData[key]} onChange={(event) => setProfileData((value) => ({ ...value, [key]: Number(event.target.value) }))} /><em>mm</em></div></label>)}
              </>}
            </div>
            </>}
            {existingProfile && <p className="muted small">使用已保存草图“{existingProfile.name}”，保存特征时重新求解并验证闭合轮廓。</p>}
            <div className="parameter-fields">
              <label className="parameter-field"><span>拉伸/切除长度</span><div><input type="number" min="0.01" step="any" value={profileData.length} onChange={(event) => setProfileData((value) => ({ ...value, length: Number(event.target.value) }))} /><em>mm</em></div></label>
              <label className="parameter-field"><span>反向</span><div><input type="checkbox" checked={reverse} onChange={(event) => setReverse(event.target.checked)} /></div></label>
            </div>
            {["cut", "hole"].includes(type) && <ParameterInputs
              descriptors={descriptors.filter((descriptor) => descriptor.key.startsWith("channel_"))}
              values={params} onChange={updateParameter} />}
          </>}
          {type === "boolean" && <section className="assumptions">
            <strong>布尔运算</strong>
            <p>目标体保留并更新；工具体会从装配中消耗。运算只接受未放置的原生零件根体；工具体不能带有后续特征。分割会生成独立零件。</p>
          </section>}
          {["fillet", "chamfer", "hollow", "draft"].includes(type) && <section className="assumptions">
            <strong>{type === "hollow" ? "开口面" : type === "draft" ? "拔模面" : "处理目标"}</strong>
            <p>{selectedTopologyForType && topologySelection
              ? `${topologySelection.partName} · ${topologySelection.reference.geometry_type} · v${topologySelection.designVersion}`
              : topologySelection ? "当前拓扑目标类型、零件或修订不匹配；请重新选择。"
                : type === "fillet" || type === "chamfer" ? params.edge_set === "all" ? "默认处理目标零件的全部边。也可选择一条边或一个面处理局部边界。"
                  : "局部处理需要选择当前版本中唯一的 B-rep 边或面。"
                  : "此操作需要选择当前版本中唯一的 B-rep 面。"}</p>
            <button type="button" className="secondary" onClick={onPickTopology} disabled={!!busy}>
              在视口选择{requiredTopologyKind === "edge" ? "一条边" : "一个面"}
            </button>
          </section>}
          <label className="stacked-label">
            特征名称
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
              maxLength={100}
            />
          </label>
          {!sketchProfileFeature && <ParameterInputs descriptors={descriptors} values={params} onChange={updateParameter} />}
          <p className="muted small">
            {sketchProfileFeature ? targetDefinition ? "草图按所选 STEP 零件的局部坐标创建；草图与特征会一起暂存，并在保存版本时验证提交。"
              : targetBodyRoot ? `草图和特征归属到“${targetBodyRoot.name}”；独立零件间不共享特征。`
                : "草图和特征会一起暂存；该根特征创建新的独立零件。"
              : targetCncFeature ? "CNC 坐标以零件包围盒最小 X/Y 和最高 Z 为基准，从 +Z 顶面加工。"
                : targetSheetFeature && type === "sheet_blank" ? "此特征会用显式输入的平板长、宽、厚度重建选中零件的实体；原始 STEP 文件仍保留为来源记录。"
                  : targetSheetFeature ? "折弯与孔槽按显式定义的平板局部坐标重建；DXF 需要匹配的折弯资料。"
                : hasSolidRoot ? "草图特征以首个参数化实体为基体；修改先暂存，保存版本时统一计算精确几何。"
                  : "坐标原点为外壳左前下角。新增特征先暂存；保存版本时统一进行精确几何计算。失败时保留当前已保存版本。"}
          </p>
        </div>
        <footer>
          <button className="secondary" type="button" onClick={onClose}>
            取消
          </button>
          <button className="primary" disabled={!!busy
            || ["fillet", "chamfer", "hollow", "draft"].includes(type) && !targetBodyRoot
            || topologyRequired && !selectedTopologyForType
            || ["revolve", "sweep", "loft"].includes(type) && params.operation === "cut" && !targetBodyRoot
            || missingPatternSource || missingPatternDatum || missingDraftDatum}>
            <Plus size={14} />
            暂存特征
          </button>
        </footer>
      </form>
    </Modal>
  );
}
function MechanismEditor({ instance, definition, topologySelection }: {
  instance: PartInstance; definition: PartDefinition; topologySelection: TopologySelection | null;
}) {
  const tool = useDesign((s) => s.tool),
    busy = useDesign((s) => s.busy),
    runDynamics = useDesign((s) => s.runDynamics),
    analysisRun = useDesign((s) => s.analysisRun),
    project = useDesign((s) => s.project)!,
    user = useDesign((s) => s.user),
    projects = useDesign((s) => s.projects);
  const readOnly = !!user && !user.is_admin
    && !["owner", "editor"].includes(projects.find((item) => item.id === project.id)?.role ?? "");
  const pendingChanges = useDesign((s) => s.pendingChanges);
  const sources = currentHistorySources(project, pendingChanges);
  const currentDatum = (datum: Datum, definitionId: string) => datum.status === "valid"
    && sources.instances.some((part) => part.definition_id === definitionId)
    && (!datum.topology_source || !datum.topology_source.topology_origin && datum.topology_source.design_version === project.current_version);
  const [datumName, setDatumName] = useState("安装基准");
  const [datumKind, setDatumKind] = useState<Datum["kind"]>("frame");
  const [datumPosition, setDatumPosition] = useState<[number, number, number]>([0, 0, 0]);
  const [datumRotation, setDatumRotation] = useState<[number, number, number]>([0, 0, 0]);
  const [editingDatumId, setEditingDatumId] = useState<string | null>(null);
  const [datumSource, setDatumSource] = useState<Datum["topology_source"]>(null);
  const selectedVertex = topologySelection?.partId === instance.instance_id
    ? vertexPointInDefinition(project, topologySelection) : null;
  const selectedDerived = topologySelection?.partId === instance.instance_id
    ? derivedPointInDefinition(project, topologySelection) : null;
  const [childId, setChildId] = useState("");
  const [jointKind, setJointKind] = useState<Joint["kind"]>("revolute");
  const [editingJointId, setEditingJointId] = useState<string | null>(null);
  const [parentDatumId, setParentDatumId] = useState("");
  const [childDatumId, setChildDatumId] = useState("");
  const [jointName, setJointName] = useState("转动关节");
  const [lower, setLower] = useState("");
  const [upper, setUpper] = useState("");
  const [driveMode, setDriveMode] = useState<NonNullable<Joint["drive"]>["mode"]>("position");
  const [driveValue, setDriveValue] = useState("");
  const [mateKind, setMateKind] = useState<AssemblyMate["kind"]>("coincident");
  const [mateChildId, setMateChildId] = useState("");
  const [mateParentDatumId, setMateParentDatumId] = useState("");
  const [mateChildDatumId, setMateChildDatumId] = useState("");
  const [mateName, setMateName] = useState("面重合");
  const [mateValue, setMateValue] = useState("");
  const [editingMateId, setEditingMateId] = useState<string | null>(null);
  const [lockedMateInstances, setLockedMateInstances] = useState<string[]>([]);
  const [mateSolveReport, setMateSolveReport] = useState<MateSolveReport | null>(project.mate_solution);
  const [duration, setDuration] = useState("0.2");
  const [timeStep, setTimeStep] = useState("0.002");
  const [clearanceThreshold, setClearanceThreshold] = useState("1");
  const [maxSurfaceMotion, setMaxSurfaceMotion] = useState("1");
  const [groundInstanceId, setGroundInstanceId] = useState("");
  const [springEnabled, setSpringEnabled] = useState(false);
  const [springKind, setSpringKind] = useState<"linear" | "rotational">("linear");
  const [springChildId, setSpringChildId] = useState("");
  const [springParentDatumId, setSpringParentDatumId] = useState("");
  const [springChildDatumId, setSpringChildDatumId] = useState("");
  const [springStiffness, setSpringStiffness] = useState("");
  const [springDamping, setSpringDamping] = useState("");
  const [springRest, setSpringRest] = useState("0");
  const [topology, setTopology] = useState<{
    components: { instance_ids: string[]; joint_ids: string[]; topology: "open" | "closed" }[];
    unconnected_instance_ids: string[]; invalid_joint_ids: string[];
  } | null>(null);
  const physicalInstances = sources.instances.filter((part) => {
    const partDefinition = project.part_definitions.find((item) => item.definition_id === part.definition_id);
    return partDefinition?.kind !== "reference";
  });
  const dynamicInstances = physicalInstances.filter((part) => {
    const partDefinition = project.part_definitions.find((item) => item.definition_id === part.definition_id);
    return partDefinition?.kind === "manufactured" && !!partDefinition.manufacturing
      && project.geometry?.parts.some((geometryPart) => geometryPart.part_id === part.instance_id);
  });
  const children = physicalInstances.filter((part) => part.instance_id !== instance.instance_id);
  const child = children.find((part) => part.instance_id === childId) ?? children[0];
  const childDefinition = child && project.part_definitions.find((item) => item.definition_id === child.definition_id);
  const mateChildren = physicalInstances.filter((part) => part.instance_id !== instance.instance_id);
  const mateChild = mateChildren.find((part) => part.instance_id === mateChildId) ?? mateChildren[0];
  const mateChildDefinition = mateChild && project.part_definitions.find((item) => item.definition_id === mateChild.definition_id);
  const allowedMateDatum = (datum: Datum) => {
    if (datum.status !== "valid") return false;
    if (mateKind === "coincident") return ["point", "frame", "plane"].includes(datum.kind);
    if (mateKind === "coaxial") return ["axis", "frame"].includes(datum.kind);
    if (mateKind === "distance") return ["point", "frame"].includes(datum.kind);
    return ["axis", "plane", "frame"].includes(datum.kind);
  };
  const mateParentDatums = definition.datums.filter((datum) => allowedMateDatum(datum) && currentDatum(datum, definition.definition_id));
  const selectedMateParentDatum = mateParentDatums.find((datum) => datum.datum_id === mateParentDatumId) ?? mateParentDatums[0];
  const mateDatumPairAllowed = (parent: Datum, child: Datum) => mateKind !== "coincident"
    || (parent.kind === "plane" ? ["plane", "point"].includes(child.kind)
      : child.kind === "plane" ? parent.kind === "point"
        : ["point", "frame"].includes(parent.kind) && ["point", "frame"].includes(child.kind));
  const mateChildDatums = (mateChildDefinition?.datums ?? []).filter((datum) => allowedMateDatum(datum) && currentDatum(datum, mateChildDefinition!.definition_id)
    && (!selectedMateParentDatum || mateDatumPairAllowed(selectedMateParentDatum, datum)));
  const selectedMateChildDatum = mateChildDatums.find((datum) => datum.datum_id === mateChildDatumId) ?? mateChildDatums[0];
  const springChild = dynamicInstances.find((part) => part.instance_id === springChildId)
    ?? dynamicInstances.find((part) => part.instance_id !== instance.instance_id);
  const springChildDefinition = springChild && project.part_definitions.find((item) => item.definition_id === springChild.definition_id);
  const allowedDatum = (datum: Datum) => datum.status === "valid"
    && (jointKind === "fixed" ? datum.kind === "frame" : datum.kind === "axis" || datum.kind === "frame");
  const parentDatums = definition.datums.filter((datum) => allowedDatum(datum) && currentDatum(datum, definition.definition_id));
  const childDatums = childDefinition?.datums.filter((datum) => allowedDatum(datum) && currentDatum(datum, childDefinition.definition_id)) ?? [];
  const springDatumAllowed = (datum: Datum) => datum.status === "valid"
    && (springKind === "linear" ? datum.kind === "point" || datum.kind === "frame" : datum.kind === "axis" || datum.kind === "frame");
  const springParentDatums = definition.datums.filter((datum) => springDatumAllowed(datum) && currentDatum(datum, definition.definition_id));
  const springChildDatums = springChildDefinition?.datums.filter((datum) => springDatumAllowed(datum) && currentDatum(datum, springChildDefinition.definition_id)) ?? [];
  const selectedSpringParent = springParentDatums.find((datum) => datum.datum_id === springParentDatumId) ?? springParentDatums[0];
  const selectedSpringChild = springChildDatums.find((datum) => datum.datum_id === springChildDatumId) ?? springChildDatums[0];
  const visibleAnalysis = analysisRun?.project_id === project.id ? analysisRun : null;
  const lastSample = visibleAnalysis?.result?.samples[visibleAnalysis.result.samples.length - 1];
  const trajectory = visibleAnalysis?.result?.trajectory;
  const instanceName = (id: string) => project.instances.find((part) => part.instance_id === id)?.name ?? id;
  const selectedParentDatum = parentDatums.find((datum) => datum.datum_id === parentDatumId) ?? parentDatums[0];
  const selectedChildDatum = childDatums.find((datum) => datum.datum_id === childDatumId) ?? childDatums[0];
  useEffect(() => { setMateSolveReport(project.mate_solution); }, [project.current_version, project.mate_solution]);
  const quaternion = (degrees: [number, number, number]) => {
    const [x, y, z] = degrees.map((angle) => angle * Math.PI / 360);
    const sx = Math.sin(x), cx = Math.cos(x), sy = Math.sin(y), cy = Math.cos(y), sz = Math.sin(z), cz = Math.cos(z);
    return [sx * cy * cz - cx * sy * sz, cx * sy * cz + sx * cy * sz,
      cx * cy * sz - sx * sy * cz, cx * cy * cz + sx * sy * sz] as Pose["rotation_xyzw"];
  };
  const eulerDegrees = (rotation: Pose["rotation_xyzw"]): [number, number, number] => {
    const [x, y, z, w] = rotation;
    return [Math.atan2(2 * (w * x + y * z), 1 - 2 * (x * x + y * y)),
      Math.asin(Math.max(-1, Math.min(1, 2 * (w * y - z * x)))),
      Math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))]
      .map((angle) => angle * 180 / Math.PI) as [number, number, number];
  };
  const field = (label: string, value: number, onChange: (value: number) => void, unit = "mm") => (
    <label className="parameter-field" key={label}><span>{label}</span><div>
      <input aria-label={label} type="number" step="any" value={value}
        onChange={(event) => onChange(Number(event.target.value))} /><em>{unit}</em>
    </div></label>
  );
  const optionalField = (label: string, value: string, onChange: (value: string) => void, unit: string) => (
    <label className="parameter-field" key={label}><span>{label}</span><div>
      <input aria-label={label} type="number" step="any" value={value}
        onChange={(event) => onChange(event.target.value)} /><em>{unit}</em>
    </div></label>
  );
  return <div className="inspector-section">
    <div className="section-label">装配基准与关节 <span>按实例引用命名基准</span></div>
    {definition.kind === "reference" ? <p className="muted small">参考包络不能作为运动关节的实体。</p> : <>
      <form onSubmit={(event) => {
        event.preventDefault();
        void tool(editingDatumId ? "update_datum" : "create_datum", { definition_id: definition.definition_id, datum: {
          datum_id: editingDatumId ?? `datum-${crypto.randomUUID()}`, name: datumName, kind: datumKind,
          pose: { translation_mm: datumPosition, rotation_xyzw: quaternion(datumRotation) }, topology_source: datumSource,
          status: "valid", invalid_reason: null,
        } }, `${editingDatumId ? "更新" : "添加"} ${instance.name} 的基准`).then((result) => {
          if (result) { setEditingDatumId(null); setDatumSource(null); }
        });
      }}>
        <label className="stacked-label">基准名称<input value={datumName} maxLength={100} required
          onChange={(event) => setDatumName(event.target.value)} /></label>
        <label className="stacked-label">类型<select value={datumKind} disabled={datumSource !== null}
          onChange={(event) => setDatumKind(event.target.value as Datum["kind"])}>
          <option value="frame">坐标系</option><option value="axis">轴（局部 +Z）</option>
          <option value="plane">平面（局部 XY）</option><option value="point">点</option>
        </select></label>
        <button className="secondary" type="button" disabled={!selectedVertex || !topologySelection || !!busy || readOnly
          || useDesign.getState().pendingChanges.length > 0} onClick={() => {
          if (!selectedVertex || !topologySelection) return;
          setEditingDatumId(null); setDatumKind("point"); setDatumName(`${instance.name} 顶点基准`);
          setDatumPosition(selectedVertex); setDatumRotation([0, 0, 0]);
          setDatumSource({ kind: "vertex", part_id: instance.instance_id,
            reference_id: topologySelection.reference.reference_id, fingerprint: topologySelection.reference.fingerprint,
            design_version: topologySelection.designVersion, topology_origin: null });
        }}>使用选中顶点</button>
        {topologySelection?.edgePoint && <button className="secondary" type="button"
          disabled={!selectedDerived || !!busy || readOnly || useDesign.getState().pendingChanges.length > 0}
          onClick={() => {
            if (!selectedDerived || !topologySelection.edgePoint) return;
            const derived = topologySelection.edgePoint;
            setEditingDatumId(null); setDatumKind("point");
            setDatumName(`${instance.name} ${derived.point_role === "center" ? "圆心" : "端点"}基准`);
            setDatumPosition(selectedDerived); setDatumRotation([0, 0, 0]);
            setDatumSource({ kind: "edge", part_id: instance.instance_id,
              reference_id: topologySelection.reference.reference_id, fingerprint: topologySelection.reference.fingerprint,
              design_version: topologySelection.designVersion, topology_origin: null, source_key: topologySelection.reference.source_keys![0],
              point_role: derived.point_role, endpoint_source_key: derived.endpoint_source_key });
          }}>使用选中派生点</button>}
        {datumSource && <p className="muted small">关联{datumSource.kind === "vertex" ? "顶点" : datumSource.kind === "edge" ? datumSource.point_role === "center" ? "派生圆心" : "派生端点" : "平面"} · v{datumSource.design_version}。
          位置和旋转可编辑，保存后随唯一几何来源更新。
          {datumSource.design_version !== project.current_version && " 来源修订已变化，请取消编辑后重新选择。"}</p>}
        <div className="parameter-fields">
          {(["X", "Y", "Z"] as const).map((axis, index) => field(`基准位置 ${axis}`, datumPosition[index], (value) =>
            setDatumPosition((current) => current.map((item, i) => i === index ? value : item) as typeof datumPosition)))}
          {(["X", "Y", "Z"] as const).map((axis, index) => field(`基准旋转 ${axis}`, datumRotation[index], (value) =>
            setDatumRotation((current) => current.map((item, i) => i === index ? value : item) as typeof datumRotation), "°"))}
        </div>
        <p className="muted small">坐标和方向相对零件定义局部坐标；轴与平面分别使用局部 +Z 和 XY。基准先暂存，保存版本后生效。</p>
        <button className="secondary" disabled={!!busy || readOnly
          || !!datumSource && datumSource.design_version !== project.current_version}>{editingDatumId ? "暂存基准修改" : "暂存基准"}</button>
        {(editingDatumId || datumSource) && <button className="secondary" type="button" disabled={!!busy}
          onClick={() => { setEditingDatumId(null); setDatumSource(null); }}>{editingDatumId ? "取消编辑" : datumSource?.kind === "edge" ? "取消派生点关联" : "取消顶点关联"}</button>}
      </form>
      <ul className="operation-list">
        {definition.datums.map((datum) => <li key={datum.datum_id}>
          <div><strong>{datum.name}</strong><span>{datum.kind} · {datum.datum_id}{datum.status === "invalid" ? ` · ${datum.invalid_reason}` : ""}</span></div>
          <button className="icon-button" aria-label={`编辑基准 ${datum.name}`} disabled={!!busy || readOnly}
            onClick={() => {
              setEditingDatumId(datum.datum_id); setDatumName(datum.name); setDatumKind(datum.kind);
              setDatumPosition(datum.pose.translation_mm); setDatumRotation(eulerDegrees(datum.pose.rotation_xyzw));
              setDatumSource(datum.topology_source);
            }}>编辑</button>
          <button className="icon-button" aria-label={`删除基准 ${datum.name}`} disabled={!!busy || readOnly}
            onClick={() => window.confirm(`删除基准“${datum.name}”？引用它的关节会失效。`)
              && void tool("delete_datum", { definition_id: definition.definition_id, datum_id: datum.datum_id, confirm: true }, `删除基准 ${datum.name}`)}>
            <Trash2 size={14} />
          </button>
        </li>)}
      </ul>
      {children.length > 0 ? <form onSubmit={(event) => {
        event.preventDefault();
        if (!child || !childDefinition || !selectedParentDatum || !selectedChildDatum) return;
        const limits = lower !== "" || upper !== "" ? { lower: lower === "" ? null : Number(lower), upper: upper === "" ? null : Number(upper) } : null;
        const drive = jointKind !== "fixed" && driveValue !== "" ? { mode: driveMode, value: Number(driveValue) } : null;
        void tool(editingJointId ? "update_joint" : "create_joint", { joint: {
          joint_id: editingJointId ?? `joint-${crypto.randomUUID()}`, name: jointName, kind: jointKind,
          parent_instance_id: instance.instance_id, child_instance_id: child.instance_id,
          parent_datum_id: selectedParentDatum.datum_id, child_datum_id: selectedChildDatum.datum_id,
          limits: jointKind === "fixed" ? null : limits, drive,
          status: "valid", invalid_reason: null,
        } }, `${editingJointId ? "更新" : "创建"} ${jointName}`).then((result) => {
          if (result) setEditingJointId(null);
        });
      }}>
        <label className="stacked-label">连接到<select value={child?.instance_id ?? ""}
          onChange={(event) => setChildId(event.target.value)}>
          {children.map((part) => <option key={part.instance_id} value={part.instance_id}>{part.name}</option>)}
        </select></label>
        <label className="stacked-label">关节类型<select value={jointKind} onChange={(event) => {
          const next = event.target.value as Joint["kind"];
          setJointKind(next); setJointName(next === "fixed" ? "固定关节" : next === "revolute" ? "转动关节" : "移动关节");
          setLower(""); setUpper(""); setDriveMode("position"); setDriveValue("");
        }}><option value="fixed">固定</option><option value="revolute">转动</option><option value="prismatic">移动</option></select></label>
        <label className="stacked-label">本零件基准<select value={selectedParentDatum?.datum_id ?? ""}
          onChange={(event) => setParentDatumId(event.target.value)}>
          {parentDatums.map((datum) => <option key={datum.datum_id} value={datum.datum_id}>{datum.name}</option>)}
        </select></label>
        <label className="stacked-label">对方零件基准<select value={selectedChildDatum?.datum_id ?? ""}
          onChange={(event) => setChildDatumId(event.target.value)}>
          {childDatums.map((datum) => <option key={datum.datum_id} value={datum.datum_id}>{datum.name}</option>)}
        </select></label>
        <label className="stacked-label">关节名称<input value={jointName} maxLength={100} required
          onChange={(event) => setJointName(event.target.value)} /></label>
        {jointKind !== "fixed" && <>
          <div className="parameter-fields">
            {optionalField("下限", lower, setLower, jointKind === "revolute" ? "°" : "mm")}
            {optionalField("上限", upper, setUpper, jointKind === "revolute" ? "°" : "mm")}
          </div>
          <label className="stacked-label">驱动类型<select value={driveMode} onChange={(event) => setDriveMode(event.target.value as NonNullable<Joint["drive"]>["mode"])}>
            <option value="position">位置</option><option value="velocity">速度</option>
            {jointKind === "revolute" ? <option value="torque">力矩</option> : <option value="force">力</option>}
          </select></label>
          {optionalField("驱动值", driveValue, setDriveValue,
            jointKind === "revolute" ? driveMode === "torque" ? "N·m" : driveMode === "velocity" ? "°/s" : "°"
              : driveMode === "force" ? "N" : driveMode === "velocity" ? "mm/s" : "mm")}
          <p className="muted small">限位单位：转动关节为度，移动关节为毫米。驱动值是本阶段的常量设定。</p>
        </>}
        {!parentDatums.length || !childDatums.length
          ? <p className="muted small">两零件需先各自创建有效的坐标系；运动关节也可用轴基准。</p>
          : <button className="secondary" disabled={!!busy || readOnly || !child}>{editingJointId ? "暂存关节修改" : "暂存关节"}</button>}
        {editingJointId && <button className="secondary" type="button" disabled={!!busy}
          onClick={() => setEditingJointId(null)}>取消编辑</button>}
      </form> : <p className="muted small">装配中还没有其他实体零件可连接。</p>}
    </>}
    <div className="operation-list">
      {project.joints.filter((joint) => joint.parent_instance_id === instance.instance_id || joint.child_instance_id === instance.instance_id)
        .map((joint) => <div key={joint.joint_id} className="operation-row">
          <div><strong>{joint.name} · {joint.kind}</strong>
            <span>{joint.parent_instance_id} ↔ {joint.child_instance_id}{joint.status === "invalid" ? ` · ${joint.invalid_reason}` : ""}</span></div>
          {joint.parent_instance_id === instance.instance_id && <button className="icon-button" aria-label={`编辑关节 ${joint.name}`} disabled={!!busy || readOnly}
            onClick={() => {
              setEditingJointId(joint.joint_id); setChildId(joint.child_instance_id); setJointKind(joint.kind);
              setJointName(joint.name); setParentDatumId(joint.parent_datum_id); setChildDatumId(joint.child_datum_id);
              setLower(joint.limits?.lower === null || joint.limits?.lower === undefined ? "" : String(joint.limits.lower));
              setUpper(joint.limits?.upper === null || joint.limits?.upper === undefined ? "" : String(joint.limits.upper));
              setDriveMode(joint.drive?.mode ?? "position"); setDriveValue(joint.drive ? String(joint.drive.value) : "");
            }}>编辑</button>}
          <button className="icon-button" aria-label={`删除关节 ${joint.name}`} disabled={!!busy || readOnly}
            onClick={() => window.confirm(`删除关节“${joint.name}”？`)
              && void tool("delete_joint", { joint_id: joint.joint_id, confirm: true }, `删除关节 ${joint.name}`)}>
            <Trash2 size={14} />
          </button>
        </div>)}
    </div>
    <div className="section-label">装配配合 <span>{project.mates.filter((mate) => mate.status === "valid").length} 个有效</span></div>
    {mateChildren.length > 0 ? <>
      <form onSubmit={(event) => {
        event.preventDefault();
        if (!mateChild || !selectedMateParentDatum || !selectedMateChildDatum
          || ["distance", "angle"].includes(mateKind) && !Number.isFinite(Number(mateValue))) return;
        const mate: AssemblyMate = {
          mate_id: editingMateId ?? `mate-${crypto.randomUUID()}`, name: mateName, kind: mateKind,
          parent_instance_id: instance.instance_id, child_instance_id: mateChild.instance_id,
          parent_datum_id: selectedMateParentDatum.datum_id, child_datum_id: selectedMateChildDatum.datum_id,
          value: ["distance", "angle"].includes(mateKind) ? Number(mateValue) : null,
          status: "valid", invalid_reason: null,
        };
        void tool(editingMateId ? "update_mate" : "create_mate", { mate },
          `${editingMateId ? "更新" : "添加"} ${mateName}`).then((result) => {
          if (result) { setEditingMateId(null); setMateValue(""); }
        });
      }}>
        <label className="stacked-label">配合类型<select value={mateKind} disabled={!!busy || readOnly}
          onChange={(event) => {
            const next = event.target.value as AssemblyMate["kind"];
            setMateKind(next); setMateParentDatumId(""); setMateChildDatumId(""); setMateValue("");
            setMateName(next === "coincident" ? "面/点重合" : next === "coaxial" ? "同轴" : next === "distance" ? "距离" : "角度");
          }}>
          <option value="coincident">面/点重合</option><option value="coaxial">同轴</option>
          <option value="distance">距离</option><option value="angle">角度</option>
        </select></label>
        <label className="stacked-label">配合到实例<select value={mateChild?.instance_id ?? ""} disabled={!!busy || readOnly}
          onChange={(event) => { setMateChildId(event.target.value); setMateChildDatumId(""); }}>
          {mateChildren.map((part) => <option key={part.instance_id} value={part.instance_id}>{part.name}</option>)}
        </select></label>
        <label className="stacked-label">本零件基准<select value={selectedMateParentDatum?.datum_id ?? ""} disabled={!!busy || readOnly}
          onChange={(event) => { setMateParentDatumId(event.target.value); setMateChildDatumId(""); }}>
          {mateParentDatums.map((datum) => <option key={datum.datum_id} value={datum.datum_id}>{datum.name} · {datum.kind}</option>)}
        </select></label>
        <label className="stacked-label">对方零件基准<select value={selectedMateChildDatum?.datum_id ?? ""} disabled={!!busy || readOnly}
          onChange={(event) => setMateChildDatumId(event.target.value)}>
          {mateChildDatums.map((datum) => <option key={datum.datum_id} value={datum.datum_id}>{datum.name} · {datum.kind}</option>)}
        </select></label>
        {["distance", "angle"].includes(mateKind) && optionalField("配合值", mateValue, setMateValue,
          mateKind === "distance" ? "mm" : "°")}
        <label className="stacked-label">配合名称<input value={mateName} maxLength={100} required disabled={!!busy || readOnly}
          onChange={(event) => setMateName(event.target.value)} /></label>
        <button className="secondary" disabled={!!busy || readOnly || !mateChild || !selectedMateParentDatum
          || !selectedMateChildDatum || ["distance", "angle"].includes(mateKind) && !Number.isFinite(Number(mateValue))}>
          {editingMateId ? "暂存配合修改" : "添加配合"}
        </button>
        {editingMateId && <button className="text-button" type="button" onClick={() => setEditingMateId(null)}>取消编辑</button>}
      </form>
      <div className="operation-list">
        {project.mates.filter((mate) => mate.parent_instance_id === instance.instance_id || mate.child_instance_id === instance.instance_id)
          .map((mate) => <div className="operation-row" key={mate.mate_id}>
            <div><strong>{mate.name} · {mate.kind}</strong>
              <span>{mate.parent_instance_id} ↔ {mate.child_instance_id} · {mate.parent_datum_id} / {mate.child_datum_id}
                {mate.value === null ? "" : ` · ${mate.value}${mate.kind === "distance" ? " mm" : "°"}`}
                {mate.status === "invalid" ? ` · ${mate.invalid_reason}` : ""}</span></div>
            {mate.parent_instance_id === instance.instance_id && <button className="icon-button" aria-label={`编辑配合 ${mate.name}`}
              disabled={!!busy || readOnly} onClick={() => {
                setEditingMateId(mate.mate_id); setMateKind(mate.kind); setMateChildId(mate.child_instance_id);
                setMateParentDatumId(mate.parent_datum_id); setMateChildDatumId(mate.child_datum_id);
                setMateName(mate.name); setMateValue(mate.value === null ? "" : String(mate.value));
              }}>编辑</button>}
            <button className="icon-button" aria-label={`删除配合 ${mate.name}`} disabled={!!busy || readOnly}
              onClick={() => window.confirm(`删除配合“${mate.name}”？`) && void tool("delete_mate",
                { mate_id: mate.mate_id, confirm: true }, `删除配合 ${mate.name}`)}><Trash2 size={14} /></button>
          </div>)}
      </div>
      <details className="mate-lock-list"><summary>显式固定装配中的实例</summary>
        <p className="muted small">求解不会移动这些实例。没有固定实例时，整体平移和旋转也计入自由度。</p>
        {physicalInstances.map((part) => <label className="check-label" key={part.instance_id}>
          <input type="checkbox" checked={lockedMateInstances.includes(part.instance_id)} disabled={!!busy || readOnly}
            onChange={(event) => setLockedMateInstances((current) => event.target.checked
              ? [...new Set([...current, part.instance_id])]
              : current.filter((id) => id !== part.instance_id))} />{part.name}
        </label>)}
      </details>
      <button className="secondary" type="button" disabled={!!busy || readOnly || !project.mates.length}
        onClick={async () => {
          const report = await tool("solve_assembly_mates", { locked_instance_ids: lockedMateInstances }, "求解装配配合") as MateSolveReport | undefined;
          if (report) setMateSolveReport(report);
        }}>求解装配配合</button>
      {mateSolveReport && <div className="operation-list" role="status" aria-live="polite">
        <p><strong>{mateSolveReport.status === "solved" ? "配合已求解" : mateSolveReport.status === "underconstrained"
          ? `欠约束 · ${mateSolveReport.degrees_of_freedom} 个自由度`
          : mateSolveReport.status === "overconstrained" ? "过约束"
            : mateSolveReport.status === "conflict" ? "配合冲突" : mateSolveReport.status === "no_mates" ? "没有配合" : "配合无效"}</strong>
          {` · v${mateSolveReport.design_version} · 最大位置残差 ${mateSolveReport.maximum_position_error_mm.toExponential(2)} mm · 最大角残差 ${mateSolveReport.maximum_angle_error_degrees.toExponential(2)}°`}</p>
        {mateSolveReport.diagnostics.map((message) => <p className="muted small" key={message}>{message}</p>)}
      </div>}
    </> : <p className="muted small">装配中还没有其他实体零件可添加配合。</p>}
    <button className="secondary" type="button" disabled={!!busy || readOnly} onClick={async () => {
      const result = await tool("list_assembly", {}, "读取关节拓扑") as { joint_topology?: typeof topology } | undefined;
      setTopology(result?.joint_topology ?? null);
    }}>读取开链/闭环关系</button>
    {topology && <p className="muted small">{topology.components.length
      ? topology.components.map((component) => `${component.topology === "closed" ? "闭环" : "开链"}：${component.instance_ids.join(" ↔ ")}`).join("；")
      : "尚无有效关节"}{topology.invalid_joint_ids.length ? `；失效关节：${topology.invalid_joint_ids.join("、")}` : ""}</p>}
    <p className="muted small">拓扑分类不验证闭环可动性；Chrono 按当前版本计算刚体运动。仿真每步检查关节限位，超限即失败。</p>
    <div className="analysis-controls">
      <strong>刚体动力学 · Chrono 10.0.0</strong>
      <div className="parameter-fields">
        <label className="stacked-label">时长 (s)<input type="number" min="0.001" max="20" step="0.001" value={duration}
          onChange={(event) => setDuration(event.target.value)} /></label>
        <label className="stacked-label">步长 (s)<input type="number" min="0.0001" max="0.02" step="0.0001" value={timeStep}
          onChange={(event) => setTimeStep(event.target.value)} /></label>
      </div>
      <div className="parameter-fields">
        <label className="stacked-label">近距阈值 (mm)<input type="number" min="0" max="50" step="0.1" value={clearanceThreshold}
          onChange={(event) => setClearanceThreshold(event.target.value)} /></label>
        <label className="stacked-label">最大表面采样位移 (mm)<input type="number" min="0.01" max="50" step="0.1" value={maxSurfaceMotion}
          onChange={(event) => setMaxSurfaceMotion(event.target.value)} /></label>
      </div>
      <label className="stacked-label">固定实例<select value={groundInstanceId} onChange={(event) => setGroundInstanceId(event.target.value)}>
        <option value="">无，整体自由运动</option>
        {dynamicInstances.map((part) => <option key={part.instance_id} value={part.instance_id}>{part.name}</option>)}
      </select></label>
      <label className="check-label"><input type="checkbox" checked={springEnabled} disabled={readOnly}
        onChange={(event) => setSpringEnabled(event.target.checked)} />加入一个弹簧/阻尼器</label>
      {springEnabled && springChild && <>
        <div className="parameter-fields analysis-control-row">
          <label className="stacked-label">类型<select value={springKind} onChange={(event) => setSpringKind(event.target.value as typeof springKind)}>
            <option value="linear">线性</option><option value="rotational">转动</option>
          </select></label>
          <label className="stacked-label">连接零件<select value={springChild.instance_id} onChange={(event) => setSpringChildId(event.target.value)}>
            {dynamicInstances.filter((part) => part.instance_id !== instance.instance_id).map((part) =>
              <option key={part.instance_id} value={part.instance_id}>{part.name}</option>)}
          </select></label>
        </div>
        <div className="parameter-fields analysis-control-row">
          <label className="stacked-label">本零件基准<select value={selectedSpringParent?.datum_id ?? ""} onChange={(event) => setSpringParentDatumId(event.target.value)}>
            {springParentDatums.map((datum) => <option key={datum.datum_id} value={datum.datum_id}>{datum.name}</option>)}
          </select></label>
          <label className="stacked-label">对方基准<select value={selectedSpringChild?.datum_id ?? ""} onChange={(event) => setSpringChildDatumId(event.target.value)}>
            {springChildDatums.map((datum) => <option key={datum.datum_id} value={datum.datum_id}>{datum.name}</option>)}
          </select></label>
        </div>
        <div className="parameter-fields analysis-control-row">
          <label className="stacked-label">刚度 {springKind === "linear" ? "(N/m)" : "(N·m/rad)"}<input type="number" min="0" max="1000000000000" step="any" value={springStiffness} onChange={(event) => setSpringStiffness(event.target.value)} /></label>
          <label className="stacked-label">阻尼 {springKind === "linear" ? "(N·s/m)" : "(N·m·s/rad)"}<input type="number" min="0" max="1000000000000" step="any" value={springDamping} onChange={(event) => setSpringDamping(event.target.value)} /></label>
        </div>
        <label className="stacked-label">静止长度 (m) / 静止角 (rad)<input type="number" min={springKind === "linear" ? "0" : undefined} max="1000000" step="any" value={springRest} onChange={(event) => setSpringRest(event.target.value)} /></label>
        <p className="muted small">需在两个零件上先创建有效点/坐标系基准；转动弹簧需有效轴/坐标系基准。刚度和阻尼至少有一个大于零。</p>
      </>}
      {springEnabled && !springChild && <p className="muted small">添加弹簧/阻尼器至少需要两个有材料快照的制造实例。</p>}
      <button className="secondary" type="button" disabled={!!busy || readOnly || !dynamicInstances.length || !Number(duration) || !Number(timeStep)
        || Math.ceil(Number(duration) / Number(timeStep)) > 2000
        || !Number.isFinite(Number(clearanceThreshold)) || Number(clearanceThreshold) < 0 || Number(clearanceThreshold) > 50
        || !Number.isFinite(Number(maxSurfaceMotion)) || Number(maxSurfaceMotion) <= 0 || Number(maxSurfaceMotion) > 50
        || (springEnabled && (!springChild || !selectedSpringParent || !selectedSpringChild
          || !Number.isFinite(Number(springRest)) || Number(springStiffness) < 0 || Number(springDamping) < 0
          || Number(springStiffness) === 0 && Number(springDamping) === 0))}
        onClick={() => void runDynamics({duration_s: Number(duration), time_step_s: Number(timeStep),
          ground_instance_ids: groundInstanceId ? [groundInstanceId] : [],
          clearance_threshold_mm: Number(clearanceThreshold), max_surface_motion_mm: Number(maxSurfaceMotion),
          springs: springEnabled ? [{
            spring_id: "spring-editor", kind: springKind,
            parent_instance_id: instance.instance_id, child_instance_id: springChild!.instance_id,
            parent_datum_id: selectedSpringParent!.datum_id, child_datum_id: selectedSpringChild!.datum_id,
            ...(springKind === "linear" ? { stiffness_n_m: Number(springStiffness), damping_n_s_m: Number(springDamping), rest_length_m: Number(springRest) }
              : { stiffness_n_m_rad: Number(springStiffness), damping_n_m_s_rad: Number(springDamping), rest_angle_rad: Number(springRest) }),
          } as SpringDamper] : []})}>
        {busy === "运行 Chrono 动力学分析" ? "提交中…" : "运行动力学分析"}
      </button>
      {visibleAnalysis?.status === "running" && <button className="text-button" type="button" onClick={() => void useDesign.getState().cancelDynamics()}>取消分析</button>}
      {visibleAnalysis && <div className="operation-list" role="status" aria-live="polite">
        <p><strong>{visibleAnalysis.status === "completed" ? "分析完成" : visibleAnalysis.status === "running" ? "分析中" : "分析失败"}</strong>
          {` · 来源 v${visibleAnalysis.design_version}`}{visibleAnalysis.stale || visibleAnalysis.design_version !== project.current_version ? " · 当前设计已更新" : ""}</p>
        {visibleAnalysis.error && <p className="muted small">{visibleAnalysis.error.message}</p>}
        {trajectory && <div className="trajectory-report">
          <p><strong>{({ clear: "采样未发现干涉", collision: "采样发现干涉", near: "发现近距", inconclusive: "采样覆盖不完整", failed: "B-rep 轨迹检查失败" } as const)[trajectory.status]}</strong>
            {` · ${trajectory.checked_sample_count}/${trajectory.solver_sample_count + trajectory.interpolated_sample_count} 个检查时刻 · ${trajectory.pair_check_count} 次零件对检查`}</p>
          <p className="muted small">{`最大相邻表面位移上界 ${trajectory.maximum_surface_motion_mm.toFixed(3)} mm · 目标 ${trajectory.requested_surface_motion_mm.toFixed(3)} mm · 间距阈值 ${trajectory.clearance_threshold_mm.toFixed(3)} mm`}</p>
          {trajectory.diagnostics.map((diagnostic) => <p className="muted small" key={diagnostic}>{diagnostic}</p>)}
          {trajectory.collisions.slice(0, 8).map((pair) => <div className="operation-row" key={pair.part_ids.join(":")}>
            <div><strong>{pair.part_ids.map(instanceName).join(" ↔ ")} · 干涉</strong>
              <span>{`首次采样于 ${pair.first_sampled_collision_time_s?.toFixed(4) ?? "—"} s · 最大重叠 ${pair.maximum_interference_volume_mm3.toFixed(3)} mm³${pair.initial_interference_volume_mm3 > 0 ? ` · 初始穿透 ${pair.initial_interference_volume_mm3.toFixed(3)} mm³` : ""}`}</span></div>
          </div>)}
          {trajectory.collisions.length > 8 && <p className="muted small">另有 {trajectory.collisions.length - 8} 对干涉零件。</p>}
          {trajectory.near_pairs.slice(0, 8).map((pair) => <div className="operation-row" key={pair.part_ids.join(":")}>
            <div><strong>{pair.part_ids.map(instanceName).join(" ↔ ")} · 最近间距</strong>
              <span>{`${pair.minimum_distance_mm?.toFixed(3) ?? "—"} mm · t=${pair.closest_time_s?.toFixed(4) ?? "—"} s`}</span></div>
          </div>)}
          {trajectory.near_pairs.length > 8 && <p className="muted small">另有 {trajectory.near_pairs.length - 8} 对零件处于近距阈值内。</p>}
          <p className="muted small">检查仅覆盖输出时刻与细化后的离散采样；覆盖完整表示达到所设采样位移上界，不构成连续无碰撞证明。</p>
        </div>}
        {lastSample?.bodies.map((body) => <div className="operation-row" key={body.instance_id}>
          <div><strong>{project.instances.find((part) => part.instance_id === body.instance_id)?.name ?? body.instance_id}</strong>
            <span>质心 {body.position_m.map((value) => (value * 1000).toFixed(2)).join(", ")} mm · 速度 {body.velocity_m_s.map((value) => value.toFixed(3)).join(", ")} m/s</span>
            <span>加速度 {body.acceleration_m_s2.map((value) => value.toFixed(3)).join(", ")} m/s²</span>
            <span>相对转角 XYZ {eulerDegrees(body.rotation_xyzw).map((value) => value.toFixed(2)).join(", ")}° · 角速度 {body.angular_velocity_rad_s.map((value) => value.toFixed(3)).join(", ")} rad/s</span>
            <span>角加速度 {body.angular_acceleration_rad_s2.map((value) => value.toFixed(3)).join(", ")} rad/s²</span></div>
        </div>)}
        {lastSample?.joint_reactions.map((reaction) => <div className="operation-row" key={reaction.joint_id}>
          <div><strong>{project.joints.find((joint) => joint.joint_id === reaction.joint_id)?.name ?? reaction.joint_id} · 关节反力</strong>
            <span>{reaction.force_n && reaction.torque_nm
              ? `力 ${reaction.force_n.map((value) => value.toFixed(3)).join(", ")} N · 力矩 ${reaction.torque_nm.map((value) => value.toFixed(3)).join(", ")} N·m`
              : "初始时刻尚未计算约束反力"}</span></div>
        </div>)}
        {lastSample?.spring_reactions.map((reaction) => <div className="operation-row" key={reaction.spring_id}>
          <div><strong>{reaction.spring_id} · 弹簧/阻尼器响应</strong>
            <span>{reaction.force_n === null ? "" : `力 ${reaction.force_n.toFixed(3)} N`}{reaction.torque_nm === null ? "" : `力矩 ${reaction.torque_nm.toFixed(3)} N·m`}</span></div>
        </div>)}
        <p className="muted small">{lastSample ? `${visibleAnalysis.result?.samples.length} 个输出时刻 · t=${lastSample.time_s.toFixed(4)} s` : "结果与输入版本绑定；输出包含质心轨迹、加速度与关节/弹簧反力。"}</p>
      </div>}
    </div>
  </div>;
}

function PartInstanceEditor({ instance, definition, topologySelection }: {
  instance: PartInstance; definition: PartDefinition; topologySelection: TopologySelection | null;
}) {
  const tool = useDesign((s) => s.tool),
    busy = useDesign((s) => s.busy),
    exportPartFdm = useDesign((s) => s.exportPartFdm),
    exportPartCnc = useDesign((s) => s.exportPartCnc),
    exportPartSheet = useDesign((s) => s.exportPartSheet),
    analysisRun = useDesign((s) => s.analysisRun),
    staticRun = useDesign((s) => s.staticAnalysisRun), staticField = useDesign((s) => s.staticField),
    runStaticAnalysis = useDesign((s) => s.runStaticAnalysis), cancelStaticAnalysis = useDesign((s) => s.cancelStaticAnalysis),
    showStaticField = useDesign((s) => s.showStaticField), clearStaticField = useDesign((s) => s.clearStaticField),
    project = useDesign((s) => s.project)!, user = useDesign((s) => s.user), projects = useDesign((s) => s.projects);
  const readOnly = !!user && !user.is_admin
    && !["owner", "editor"].includes(projects.find((item) => item.id === project.id)?.role ?? "");
  const [pose, setPose] = useState<Pose>(instance.pose);
  const [materials, setMaterials] = useState<MaterialSnapshot[]>([]);
  const [processes, setProcesses] = useState<ProcessCatalogEntry[]>([]);
  const [materialId, setMaterialId] = useState(definition.manufacturing?.material.material_id ?? "");
  const [bendForm, setBendForm] = useState({
    material_grade: definition.manufacturing?.sheet_metal_bend_data?.material_grade ?? "",
    thickness_mm: definition.manufacturing?.sheet_metal_bend_data ? String(definition.manufacturing.sheet_metal_bend_data.thickness_mm) : "",
    inside_radius_mm: definition.manufacturing?.sheet_metal_bend_data ? String(definition.manufacturing.sheet_metal_bend_data.inside_radius_mm) : "",
    k_factor: definition.manufacturing?.sheet_metal_bend_data ? String(definition.manufacturing.sheet_metal_bend_data.k_factor) : "",
    source_title: definition.manufacturing?.sheet_metal_bend_data?.source_title ?? "",
    source_revision: definition.manufacturing?.sheet_metal_bend_data?.source_revision ?? "",
    source_url: definition.manufacturing?.sheet_metal_bend_data?.source_url ?? "",
    retrieved_on: definition.manufacturing?.sheet_metal_bend_data?.retrieved_on ?? "",
  });
  const [catalogError, setCatalogError] = useState("");
  const [catalogReady, setCatalogReady] = useState(false);
  const [supportAxis, setSupportAxis] = useState<"x" | "y" | "z">("x");
  const [loadAxis, setLoadAxis] = useState<"x" | "y" | "z">("x");
  const [supportSide, setSupportSide] = useState<"min" | "max">("min");
  const [loadSide, setLoadSide] = useState<"min" | "max">("max");
  const [supportKind, setSupportKind] = useState<"fixed" | "displacement">("fixed");
  const [displacement, setDisplacement] = useState<[string, string, string]>(["0", "0", "0"]);
  const [loadKind, setLoadKind] = useState<"force" | "pressure" | "moment">("force");
  const [staticLoadMode, setStaticLoadMode] = useState<"manual" | "dynamics">("manual");
  const [dynamicSampleTime, setDynamicSampleTime] = useState("");
  const [dynamicBindings, setDynamicBindings] = useState<Record<string, { axis: "x" | "y" | "z"; side: "min" | "max" }>>({});
  const [targetElementSize, setTargetElementSize] = useState("5");
  const [force, setForce] = useState<[string, string, string]>(["100", "0", "0"]);
  const [pressure, setPressure] = useState("100000");
  const [moment, setMoment] = useState<[string, string, string]>(["0", "0", "1"]);
  const [isotropicConfirmed, setIsotropicConfirmed] = useState(false);
  useEffect(() => setPose(instance.pose), [instance]);
  useEffect(() => {
    const first = analysisRun?.result?.samples.find((sample) => sample.time_s > 0);
    setDynamicSampleTime(first ? String(first.time_s) : "");
    setDynamicBindings({});
  }, [analysisRun?.run_id, analysisRun?.status]);
  useEffect(() => setMaterialId(definition.manufacturing?.material.material_id ?? ""), [definition]);
  useEffect(() => {
    const bend = definition.manufacturing?.sheet_metal_bend_data;
    setBendForm({
      material_grade: bend?.material_grade ?? "", thickness_mm: bend ? String(bend.thickness_mm) : "",
      inside_radius_mm: bend ? String(bend.inside_radius_mm) : "", k_factor: bend ? String(bend.k_factor) : "",
      source_title: bend?.source_title ?? "", source_revision: bend?.source_revision ?? "",
      source_url: bend?.source_url ?? "", retrieved_on: bend?.retrieved_on ?? "",
    });
  }, [definition]);
  useEffect(() => {
    let active = true;
    void Promise.all([loadMaterialCatalog(), loadProcessCatalog()])
      .then(([materialRows, processRows]) => {
        if (!active) return;
        setMaterials(materialRows);
        setProcesses(processRows);
        setCatalogReady(true);
      })
      .catch((error: unknown) => {
        if (active) setCatalogError(error instanceof Error ? error.message : "无法加载制造目录");
      });
    return () => { active = false; };
  }, []);
  const dirty = JSON.stringify(pose) !== JSON.stringify(instance.pose);
  const parent = project.instances.find((item) => item.instance_id === instance.parent_instance_id);
  const [qx, qy, qz, qw] = pose.rotation_xyzw;
  const angles = [
    Math.atan2(2 * (qw * qx + qy * qz), 1 - 2 * (qx * qx + qy * qy)),
    Math.asin(Math.max(-1, Math.min(1, 2 * (qw * qy - qz * qx)))),
    Math.atan2(2 * (qw * qz + qx * qy), 1 - 2 * (qy * qy + qz * qz)),
  ].map((angle) => angle * 180 / Math.PI);
  const setAngles = (axis: number, degrees: number) => {
    const euler = angles.map((angle, index) => index === axis ? degrees * Math.PI / 180 : angle * Math.PI / 180);
    const [x, y, z] = euler.map((angle) => angle / 2);
    const sx = Math.sin(x), cx = Math.cos(x), sy = Math.sin(y), cy = Math.cos(y), sz = Math.sin(z), cz = Math.cos(z);
    setPose((current) => ({ ...current, rotation_xyzw: [sx * cy * cz - cx * sy * sz,
      cx * sy * cz + sx * cy * sz, cx * cy * sz - sx * sy * cz, cx * cy * cz + sx * sy * sz] }));
  };
  const field = (label: string, value: number, update: (value: number) => void, unit = "mm") => (
    <label className="parameter-field" key={label}>
      <span>{label}</span>
      <div><input aria-label={label} type="number" step="any" value={value}
        onChange={(event) => update(Number(event.target.value))} /><em>{unit}</em></div>
    </label>
  );
  const selectedMaterial = materials.find((material) => material.material_id === materialId);
  const assignedMaterialId = definition.manufacturing?.material.material_id ?? "";
  const assignedBend = definition.manufacturing?.sheet_metal_bend_data ?? null;
  const parsedBend = sheetMetalBendDataSchema.safeParse({
    ...bendForm,
    thickness_mm: Number(bendForm.thickness_mm), inside_radius_mm: Number(bendForm.inside_radius_mm),
    k_factor: Number(bendForm.k_factor),
  });
  const hasBendValues = Object.entries(bendForm).some(([key, value]) => key !== "material_grade" && value !== "");
  const bendMatchesMaterial = parsedBend.success && selectedMaterial?.process === "sheet_metal"
    && parsedBend.data.material_grade.trim().toLowerCase() === selectedMaterial.grade.trim().toLowerCase();
  const bendIncomplete = hasBendValues && (!bendMatchesMaterial || !parsedBend.success);
  const savedBend = selectedMaterial?.process === "sheet_metal" && parsedBend.success && bendMatchesMaterial
    ? parsedBend.data : null;
  const manufacturingChanged = materialId !== assignedMaterialId || JSON.stringify(savedBend) !== JSON.stringify(assignedBend);
  const canSetManufacturing = definition.source_part_id !== null || definition.source_has_geometry;
  const fdmExport = project.geometry?.part_fdm_exports.find((item) => item.instance_id === instance.instance_id);
  const cncExport = project.geometry?.part_cnc_exports.find((item) => item.instance_id === instance.instance_id);
  const fdmBuildSize = fdmExport
    ? ([0, 1, 2] as const).map((axis) => fdmExport.build_bbox.max[axis] - fdmExport.build_bbox.min[axis])
    : [];
  const analysisPart = project.geometry?.parts.find((part) => part.part_id === instance.instance_id);
  const materialSnapshot = definition.manufacturing?.material;
  const supportsStatic = definition.kind === "manufactured" && !!materialSnapshot
    && materialSnapshot.young_modulus_mpa !== null && materialSnapshot.poisson_ratio !== null && !!analysisPart;
  const visibleStaticRun = staticRun?.project_id === project.id && staticRun.request.instance_id === instance.instance_id
    ? staticRun : null;
  const faceRegion = (regionId: string, name: string, axis: "x" | "y" | "z", side: "min" | "max") => {
    if (!analysisPart) return null;
    const index = axis === "x" ? 0 : axis === "y" ? 1 : 2;
    const origin = analysisPart.bbox.min.map((value, i) => i === index
      ? analysisPart.bbox[side][i]
      : (value + analysisPart.bbox.max[i]) / 2);
    const normal: [number, number, number] = [0, 0, 0];
    normal[index] = side === "min" ? -1 : 1;
    return { region_id: regionId, name, origin_mm: origin as [number, number, number], normal };
  };
  const selectedSupport = faceRegion("support", supportKind === "fixed" ? "固定支承" : "指定位移支承", supportAxis, supportSide);
  const selectedLoad = faceRegion("load", "分布载荷", loadAxis, loadSide);
  const currentDynamicsRun = analysisRun?.project_id === project.id && analysisRun.status === "completed"
    && !analysisRun.stale && analysisRun.design_version === project.current_version && analysisRun.result
    && analysisRun.result.samples.some((sample) => sample.bodies.some((body) => body.instance_id === instance.instance_id))
    ? analysisRun : null;
  const selectedDynamicSample = currentDynamicsRun?.result?.samples.find((sample) =>
    sample.time_s > 0 && Math.abs(sample.time_s - Number(dynamicSampleTime)) <= 1e-9);
  type DynamicSource = { source_type: "joint_reaction" | "joint_actuator" | "spring"; source_id: string;
    key: string; label: string; support: boolean };
  const dynamicSources: DynamicSource[] = currentDynamicsRun ? [
    ...project.joints.filter((joint) => joint.parent_instance_id === instance.instance_id
      || joint.child_instance_id === instance.instance_id).flatMap((joint) => {
      const other = joint.parent_instance_id === instance.instance_id ? joint.child_instance_id : joint.parent_instance_id;
      const sources: DynamicSource[] = [{ source_type: "joint_reaction", source_id: joint.joint_id,
        key: `joint_reaction:${joint.joint_id}`, label: `关节反力 · ${joint.name}`,
        support: currentDynamicsRun.request.ground_instance_ids.includes(other) }];
      if (joint.drive && ["force", "torque"].includes(joint.drive.mode)) sources.push({
        source_type: "joint_actuator" as const, source_id: joint.joint_id,
        key: `joint_actuator:${joint.joint_id}`, label: `关节驱动 · ${joint.name}`, support: false,
      });
      return sources;
    }),
    ...currentDynamicsRun.request.springs.filter((spring) => spring.parent_instance_id === instance.instance_id
      || spring.child_instance_id === instance.instance_id).map((spring) => ({
      source_type: "spring" as const, source_id: spring.spring_id, key: `spring:${spring.spring_id}`,
      label: `弹簧 · ${spring.spring_id}`, support: false,
    })),
  ] : [];
  const numericForce = force.map(Number) as [number, number, number];
  const validForce = numericForce.every(Number.isFinite) && numericForce.some((value) => value !== 0);
  const numericDisplacement = displacement.map((value) => value.trim() === "" ? null : Number(value)) as [number | null, number | null, number | null];
  const validDisplacement = numericDisplacement.some((value) => value !== null)
    && numericDisplacement.every((value) => value === null || Number.isFinite(value));
  const numericPressure = Number(pressure);
  const validPressure = Number.isFinite(numericPressure) && numericPressure !== 0 && Math.abs(numericPressure) <= 1e12;
  const numericMoment = moment.map(Number) as [number, number, number];
  const validMoment = numericMoment.every(Number.isFinite) && numericMoment.some((value) => value !== 0);
  const validLoad = loadKind === "force" ? validForce : loadKind === "pressure" ? validPressure : validMoment;
  const dynamicBindingsValid = dynamicSources.every((source) => {
    if (source.support) return true;
    const plane = dynamicBindings[source.key] ?? { axis: loadAxis, side: loadSide };
    return plane.axis !== supportAxis || plane.side !== supportSide;
  });
  const validDynamicSnapshot = !!currentDynamicsRun && !!selectedDynamicSample && !!selectedSupport && dynamicBindingsValid;
  const selectedRegion = (regionId: string, name: string, axis: "x" | "y" | "z", side: "min" | "max") =>
    faceRegion(regionId, name, axis, side)!;
  const dynamicAnalysisOptions = (): Omit<StaticAnalysisRequest, "expected_version"> | null => {
    if (!currentDynamicsRun || !selectedDynamicSample || !selectedSupport || !dynamicBindingsValid) return null;
    const bindings = dynamicSources.map((source) => {
      if (source.support) return { source_type: source.source_type, source_id: source.source_id, region_id: "support" };
      const plane = dynamicBindings[source.key] ?? { axis: loadAxis, side: loadSide };
      return { source_type: source.source_type, source_id: source.source_id,
        region_id: `dynamic-${plane.axis}-${plane.side}` };
    });
    const selectedPlanes = new Map<string, ReturnType<typeof faceRegion>>();
    for (const source of dynamicSources.filter((item) => !item.support)) {
      const plane = dynamicBindings[source.key] ?? { axis: loadAxis, side: loadSide };
      const regionId = `dynamic-${plane.axis}-${plane.side}`;
      if (!selectedPlanes.has(regionId))
        selectedPlanes.set(regionId, selectedRegion(regionId, `动态连接面 ${plane.axis.toUpperCase()} ${plane.side === "min" ? "最小" : "最大"}`, plane.axis, plane.side));
    }
    const connectionRegions = [...selectedPlanes.values()].filter((region): region is NonNullable<typeof region> => region !== null);
    return {
      instance_id: instance.instance_id,
      regions: [selectedSupport, ...connectionRegions],
      boundaries: [
        { boundary_id: "support-condition", region_id: "support", kind: supportKind,
          displacement_mm: supportKind === "displacement" ? numericDisplacement : null,
          pressure_pa: null, force_n: null, moment_nm: null },
        ...connectionRegions.map((region) => ({ boundary_id: `boundary-${region.region_id}`, region_id: region.region_id,
          kind: "dynamic_wrench" as const, displacement_mm: null, pressure_pa: null, force_n: null, moment_nm: null })),
      ],
      target_element_size_mm: Number(targetElementSize), minimum_thickness_mm: null, thickness_axis: null,
      elements_through_thickness: 3, isotropic_assumption_confirmed: isotropicConfirmed,
      dynamics_snapshot: { run_id: currentDynamicsRun.run_id, sample_time_s: selectedDynamicSample.time_s, bindings },
    };
  };
  const runStatic = () => {
    if (supportKind === "displacement" && !validDisplacement) return;
    if (staticLoadMode === "dynamics") {
      const options = dynamicAnalysisOptions();
      if (options) void runStaticAnalysis(options);
      return;
    }
    if (!selectedSupport || !selectedLoad || !validLoad) return;
    void runStaticAnalysis({
      instance_id: instance.instance_id, regions: [selectedSupport, selectedLoad],
      boundaries: [
        { boundary_id: "support-condition", region_id: "support", kind: supportKind,
          displacement_mm: supportKind === "displacement" ? numericDisplacement : null,
          pressure_pa: null, force_n: null, moment_nm: null },
        { boundary_id: "applied-load", region_id: "load", kind: loadKind,
          displacement_mm: null, pressure_pa: loadKind === "pressure" ? numericPressure : null,
          force_n: loadKind === "force" ? numericForce : null,
          moment_nm: loadKind === "moment" ? numericMoment : null },
      ],
      target_element_size_mm: Number(targetElementSize), minimum_thickness_mm: null, thickness_axis: null,
      elements_through_thickness: 3, isotropic_assumption_confirmed: isotropicConfirmed,
    });
  };
  return <>
    <div className="inspector-feature">
      <span className="feature-type">{definition.kind === "purchased" ? "STEP 采购实体" : definition.kind === "reference" ? "装配节点" : "零件实例"}</span>
      <h2>{instance.name}</h2>
      <span className="mono feature-id">{instance.instance_id}</span>
    </div>
    {canSetManufacturing && <div className="inspector-section">
      <div className="section-label">制造工艺与材料 <span>按零件定义冻结</span></div>
      <label className="stacked-label">
        材料目录
        <select aria-label="制造工艺与材料" value={materialId} disabled={!catalogReady || !!busy}
          onChange={(event) => {
            const nextId = event.target.value;
            const nextMaterial = materials.find((item) => item.material_id === nextId);
            setMaterialId(nextId);
            setBendForm({ material_grade: nextMaterial?.process === "sheet_metal" ? nextMaterial.grade : "",
              thickness_mm: "", inside_radius_mm: "", k_factor: "", source_title: "", source_revision: "",
              source_url: "", retrieved_on: "" });
          }}>
          <option value="">未指定</option>
          {processes.map((process) => <optgroup key={process.process} label={`${process.name} · ${process.scope}`}>
            {materials.filter((material) => material.process === process.process).map((material) =>
              <option key={material.material_id} value={material.material_id}>{material.family} / {material.grade} · {material.revision}</option>)}
          </optgroup>)}
        </select>
      </label>
      {selectedMaterial && <p className="muted small">{processes.find((process) => process.process === selectedMaterial.process)?.scope}；来源：{selectedMaterial.source.title}（{selectedMaterial.source.revision}）。</p>}
      {selectedMaterial?.process === "sheet_metal" && <>
        <p className="muted small">创建平板/折弯特征时，请填写与该材料牌号匹配的折弯来源；系统不会推测板厚、半径或 K 因子。</p>
        <div className="parameter-fields">
          {([
            ["material_grade", "折弯资料牌号", "text"], ["thickness_mm", "板厚", "number"],
            ["inside_radius_mm", "内弯半径", "number"], ["k_factor", "K 因子", "number"],
            ["source_title", "资料名称", "text"], ["source_revision", "资料版本", "text"],
            ["source_url", "资料 URL", "url"], ["retrieved_on", "获取日期", "date"],
          ] as const).map(([key, label, type]) => <label className="parameter-field" key={key}>
            <span>{label}</span><div><input aria-label={label} type={type} step={type === "number" ? "any" : undefined}
              value={bendForm[key]} onChange={(event) => setBendForm((current) => ({ ...current, [key]: event.target.value }))} /></div>
          </label>)}
        </div>
        {bendIncomplete && <p className="muted small" role="alert">折弯资料需要完整填写，牌号必须匹配所选材料。</p>}
      </>}
      {catalogError && <p className="muted small" role="alert">{catalogError}</p>}
      <p className="muted small">导入 STEP 零件没有该工艺的参数化特征时，仍有工艺规则无法验证。</p>
      <button className="secondary" type="button" disabled={!catalogReady || !!busy || !manufacturingChanged || bendIncomplete}
        onClick={() => void tool("update_part_manufacturing", {
          definition_id: definition.definition_id, material_id: materialId || null,
          sheet_metal_bend_data: savedBend,
        }, `设置 ${instance.name} 的制造工艺和材料`)}>
        {materialId ? "暂存制造设置" : "暂存清除操作"}
      </button>
      {definition.manufacturing?.process === "fdm" && (fdmExport ? <>
        <p className="muted small">独立 STL：{fdmExport.orientation}，包围盒 {fdmBuildSize.map((value) => value.toFixed(2)).join(" × ")} mm。</p>
        <button className="secondary" type="button" disabled={!!busy}
          onClick={() => void exportPartFdm(instance.instance_id)}>下载该零件的 FDM STL</button>
      </> : <p className="muted small">当前修订没有该零件的独立 FDM STL；重新计算后生成。</p>)}
      {definition.manufacturing?.process === "cnc" && (cncExport ? <>
        <p className="muted small">独立 STEP：{(cncExport.size / 1024).toFixed(1)} KiB，已绑定当前修订。</p>
        <button className="secondary" type="button" disabled={!!busy}
          onClick={() => void exportPartCnc(instance.instance_id)}>下载该零件的 CNC STEP</button>
      </> : <p className="muted small">当前修订没有该零件的独立 CNC STEP；重新计算后生成。</p>)}
      {definition.manufacturing?.process === "sheet_metal" && (() => {
        const output = project.geometry?.part_sheet_exports.find((item) => item.instance_id === instance.instance_id)?.flat_pattern;
        return output?.status === "available" ? <>
          <p className="muted small">钣金展开 DXF：已绑定当前修订与折弯来源。</p>
          <button className="secondary" type="button" disabled={!!busy}
            onClick={() => void exportPartSheet(instance.instance_id)}>下载该零件的 DXF</button>
        </> : <p className="muted small">该零件当前没有可下载 DXF：{output?.status === "invalid_data" ? "折弯资料与参数不匹配" : output?.status === "overlap" ? "法兰区间重叠" : "尚无需要展开的折弯或缺少折弯来源"}。</p>;
      })()}
    </div>}
    <div className="inspector-section">
      <div className="section-label">线弹性静力 · C3D10 <span>CalculiX 2.23</span></div>
      {supportsStatic && analysisPart ? <>
        <label className="stacked-label">载荷来源<select value={staticLoadMode}
          onChange={(event) => setStaticLoadMode(event.target.value as typeof staticLoadMode)}>
          <option value="manual">手动静载</option>
          <option value="dynamics" disabled={!currentDynamicsRun}>Chrono 关键时刻</option>
        </select></label>
        <div className="parameter-fields">
          <label className="stacked-label">固定面法向<select value={supportAxis} onChange={(event) => setSupportAxis(event.target.value as typeof supportAxis)}>
            <option value="x">X</option><option value="y">Y</option><option value="z">Z</option>
          </select></label>
          <label className="stacked-label">固定面位置<select value={supportSide} onChange={(event) => setSupportSide(event.target.value as typeof supportSide)}>
            <option value="min">包围盒最小面</option><option value="max">包围盒最大面</option>
          </select></label>
          <label className="stacked-label">支承条件<select value={supportKind} onChange={(event) => setSupportKind(event.target.value as typeof supportKind)}>
            <option value="fixed">固定</option><option value="displacement">分量位移</option>
          </select></label>
        </div>
        {supportKind === "displacement" && <>
          <div className="parameter-fields">
            {(["X", "Y", "Z"] as const).map((axis, index) => <label className="stacked-label" key={axis}>
              位移 {axis} (mm)<input aria-label={`位移 ${axis}`} type="number" step="any" value={displacement[index]}
                onChange={(event) => setDisplacement((current) => current.map((value, item) => item === index ? event.target.value : value) as [string, string, string])} />
            </label>)}
          </div>
          <p className="muted small">清空某个分量表示该方向自由；至少指定一个分量。</p>
        </>}
        {staticLoadMode === "manual" ? <>
          <div className="parameter-fields">
            <label className="stacked-label">加载面法向<select value={loadAxis} onChange={(event) => setLoadAxis(event.target.value as typeof loadAxis)}>
              <option value="x">X</option><option value="y">Y</option><option value="z">Z</option>
            </select></label>
            <label className="stacked-label">加载面位置<select value={loadSide} onChange={(event) => setLoadSide(event.target.value as typeof loadSide)}>
              <option value="min">包围盒最小面</option><option value="max">包围盒最大面</option>
            </select></label>
            <label className="stacked-label">载荷类型<select value={loadKind} onChange={(event) => setLoadKind(event.target.value as typeof loadKind)}>
              <option value="force">分布力</option><option value="pressure">压力</option><option value="moment">力矩</option>
            </select></label>
          </div>
          {loadKind === "force" && <div className="parameter-fields">
            {(["X", "Y", "Z"] as const).map((axis, index) => <label className="stacked-label" key={axis}>
              力 {axis} (N)<input type="number" step="any" value={force[index]}
                onChange={(event) => setForce((current) => current.map((value, item) => item === index ? event.target.value : value) as [string, string, string])} />
            </label>)}
          </div>}
          {loadKind === "pressure" && <>
            <label className="stacked-label">压力 (Pa)<input type="number" step="any" value={pressure}
              onChange={(event) => setPressure(event.target.value)} /></label>
            <p className="muted small">正压力沿所选面的法向向内。</p>
          </>}
          {loadKind === "moment" && <div className="parameter-fields">
            {(["X", "Y", "Z"] as const).map((axis, index) => <label className="stacked-label" key={axis}>
              力矩 {axis} (N·m)<input type="number" step="any" value={moment[index]}
                onChange={(event) => setMoment((current) => current.map((value, item) => item === index ? event.target.value : value) as [string, string, string])} />
            </label>)}
          </div>}
        </> : <>
          <label className="stacked-label">Chrono 关键时刻<select aria-label="Chrono 关键时刻" value={dynamicSampleTime}
            onChange={(event) => setDynamicSampleTime(event.target.value)}>
            <option value="">选择输出时刻</option>
            {currentDynamicsRun?.result?.samples.filter((sample) => sample.time_s > 0
              && sample.bodies.some((body) => body.instance_id === instance.instance_id)).map((sample) =>
              <option key={sample.time_s} value={String(sample.time_s)}>{sample.time_s.toFixed(6)} s</option>)}
          </select></label>
          {currentDynamicsRun && <>
            <p className="muted small">来源动力学 v{currentDynamicsRun.design_version}；每次提交保存一个独立时刻快照。选定零件的惯性力/力矩自动分布到体网格。</p>
            {dynamicSources.filter((source) => !source.support).map((source) => {
              const plane = dynamicBindings[source.key] ?? { axis: loadAxis, side: loadSide };
              return <div className="parameter-fields" key={source.key}>
                <span className="muted small">{source.label}</span>
                <label className="stacked-label">连接面法向<select aria-label={`${source.label}面法向`} value={plane.axis}
                  onChange={(event) => setDynamicBindings((current) => ({ ...current,
                    [source.key]: { ...plane, axis: event.target.value as typeof plane.axis } }))}>
                  <option value="x">X</option><option value="y">Y</option><option value="z">Z</option>
                </select></label>
                <label className="stacked-label">连接面位置<select aria-label={`${source.label}面位置`} value={plane.side}
                  onChange={(event) => setDynamicBindings((current) => ({ ...current,
                    [source.key]: { ...plane, side: event.target.value as typeof plane.side } }))}>
                  <option value="min" disabled={plane.axis === supportAxis && supportSide === "min"}>包围盒最小面</option>
                  <option value="max" disabled={plane.axis === supportAxis && supportSide === "max"}>包围盒最大面</option>
                </select></label>
              </div>;
            })}
            {dynamicSources.some((source) => source.support) && <p className="muted small">接地关节反力不会重复施加；由当前支承面在 CalculiX 中重新求得。</p>}
            {dynamicSources.length === 0 && <p className="muted small">该零件没有关节或弹簧连接；此快照只使用惯性项。</p>}
          </>}
          {!currentDynamicsRun && <p className="muted small">先在同一设计修订运行 Chrono，完成后才能选择关键时刻。</p>}
        </>}
        <label className="stacked-label">目标单元尺寸 (mm)<input type="number" min="0.01" max="1000" step="any"
          value={targetElementSize} onChange={(event) => setTargetElementSize(event.target.value)} /></label>
        {materialSnapshot?.data_scope !== "bulk" && <label className="check-label">
          <input type="checkbox" checked={isotropicConfirmed} onChange={(event) => setIsotropicConfirmed(event.target.checked)} />
          确认按各向同性计算该材料数据
        </label>}
        <button className="secondary" type="button" disabled={!!busy || readOnly
          || !Number.isFinite(Number(targetElementSize)) || Number(targetElementSize) <= 0
          || supportKind === "displacement" && !validDisplacement || !selectedSupport
          || staticLoadMode === "manual" && (!validLoad || !selectedLoad
            || selectedSupport.origin_mm.every((value, axis) => value === selectedLoad.origin_mm[axis]))
          || staticLoadMode === "dynamics" && !validDynamicSnapshot
          || materialSnapshot?.data_scope !== "bulk" && !isotropicConfirmed}
          onClick={runStatic}>{busy === "运行线弹性静力分析" ? "提交中…" : "运行线弹性静力分析"}</button>
      </> : <p className="muted small">当前零件缺少有来源的弹性模量、泊松比或精确几何，不能静力求解。</p>}
      {visibleStaticRun && <div className="operation-list" role="status" aria-live="polite">
        <p><strong>{visibleStaticRun.status === "completed" ? "静力分析完成" : visibleStaticRun.status === "running" ? "静力分析中" : "静力分析失败"}</strong>
          {` · 来源 v${visibleStaticRun.design_version}`}{visibleStaticRun.stale || visibleStaticRun.design_version !== project.current_version ? " · 当前设计已更新" : ""}</p>
        {visibleStaticRun.error && <p className="muted small">{visibleStaticRun.error.message}</p>}
        {visibleStaticRun.status === "running" && <button className="text-button" type="button" onClick={() => void cancelStaticAnalysis()}>取消静力分析</button>}
        {visibleStaticRun.result && <>
          <div className="operation-row"><div><strong>最大 von Mises 应力</strong>
            <span>{visibleStaticRun.result.maximum_von_mises_pa.toExponential(4)} Pa · 积分点峰值</span></div></div>
          <div className="operation-row"><div><strong>最大位移</strong>
            <span>{(visibleStaticRun.result.maximum_displacement_m * 1000).toFixed(6)} mm · {visibleStaticRun.result.increments} 个收敛增量</span></div></div>
          <div className="operation-row"><div><strong>反力平衡</strong>
            <span>{`力 ${(visibleStaticRun.result.force_balance_relative_error * 100).toExponential(2)}% · 力矩 ${(visibleStaticRun.result.moment_balance_relative_error * 100).toExponential(2)}%`}</span></div></div>
          {visibleStaticRun.result.reactions.map((reaction) => <div className="operation-row" key={reaction.region_id}>
            <div><strong>{reaction.region_id} · 支承反力</strong>
              <span>{`力 ${reaction.force_n.map((value) => value.toFixed(3)).join(", ")} N · 力矩 ${reaction.moment_nm.map((value) => value.toFixed(3)).join(", ")} N·m`}</span></div>
          </div>)}
          {visibleStaticRun.result.dynamics_snapshot && <div className="operation-row">
            <div><strong>动力载荷快照</strong>
              <span>{`Chrono ${visibleStaticRun.result.dynamics_snapshot.run_id.slice(0, 8)} · t=${visibleStaticRun.result.dynamics_snapshot.sample_time_s.toFixed(6)} s · ${visibleStaticRun.result.dynamics_snapshot.connections.length} 个连接载荷 · 体惯性力 ${visibleStaticRun.result.dynamics_snapshot.body_force_n.map((value) => value.toFixed(3)).join(", ")} N`}</span>
            </div>
          </div>}
          {visibleStaticRun.result.safety_factor === null
            ? <p className="muted small">材料快照没有来源明确的设计允许应力；未计算安全系数。</p>
            : <p className="muted small">安全系数 {visibleStaticRun.result.safety_factor.toFixed(3)}，依据 {visibleStaticRun.result.allowable_source?.title}</p>}
          {visibleStaticRun.result.diagnostics.map((diagnostic) => <p className="muted small" key={diagnostic}>{diagnostic}</p>)}
          <div className="analysis-control-row">
            {staticField?.instance_id === instance.instance_id
              ? <button className="secondary" type="button" onClick={clearStaticField}>隐藏应力云图</button>
              : <button className="secondary" type="button" disabled={visibleStaticRun.design_version !== project.current_version || visibleStaticRun.stale}
                onClick={() => void showStaticField()}>显示 von Mises 应力云图</button>}
            <span className="muted small">蓝色低 · 红色高；图层覆盖当前零件外表面。</span>
          </div>
        </>}
      </div>}
      <p className="muted small">边界按当前零件包围盒外侧面选取；支承支持固定/分量位移，载荷支持全局分布力/压力/力矩。求解收敛不代表强度合格，未给设计允许应力时不显示安全系数。</p>
    </div>
    <div className="inspector-section">
      <div className="section-label">局部位姿 <span>相对父装配节点</span></div>
      {parent && <p className="dependency"><GitBranch size={13} />父级：{parent.name}</p>}
      <form onSubmit={(event) => {
        event.preventDefault();
        void tool("update_part_instance_pose", { instance_id: instance.instance_id, pose }, `定位 ${instance.name}`);
      }}>
        <div className="parameter-fields">
          {(["x", "y", "z"] as const).map((axis, index) =>
            field(`平移 ${axis.toUpperCase()}`, pose.translation_mm[index], (value) =>
              setPose((current) => ({ ...current,
                translation_mm: current.translation_mm.map((v, i) => i === index ? value : v) as Pose["translation_mm"] }))))}
          {(["X", "Y", "Z"] as const).map((axis, index) =>
            field(`旋转 ${axis}`, angles[index], (value) => setAngles(index, value), "°"))}
        </div>
        <p className="muted small">角度按 XYZ 欧拉角输入，保存版本时转为单位四元数。拖动视口中的选中零件可预览平移。</p>
        <button className="primary" disabled={!dirty || !!busy}>暂存位姿</button>
      </form>
    </div>
    {definition.import_id && <div className="inspector-section">
      <div className="section-label">STEP 来源</div>
      <p className="dependency">{project.step_imports.find((source) => source.import_id === definition.import_id)?.original_name ?? definition.import_id}</p>
      <p className="muted small">未选择零件级材料时，不继承项目默认材料。</p>
    </div>}
    <MechanismEditor key={`mechanism-${instance.instance_id}`} instance={instance} definition={definition}
      topologySelection={topologySelection} />
  </>;
}
function StepImportDialog({ onClose }: { onClose: () => void }) {
  const project = useDesign((s) => s.project),
    busy = useDesign((s) => s.busy),
    importStep = useDesign((s) => s.importStep);
  const [file, setFile] = useState<File | null>(null),
    [unit, setUnit] = useState("MM"),
    [append, setAppend] = useState(!!project);
  return (
    <Modal title="导入 STEP 装配" onClose={onClose}>
      <form onSubmit={async (event) => {
        event.preventDefault();
        if (!file) return;
        await importStep(file, file.name, unit, append);
        if (!useDesign.getState().error) onClose();
      }}>
        <div className="modal-content">
          <label className="stacked-label">
            STEP 文件
            <input type="file" accept=".step,.stp,application/step,application/octet-stream"
              onChange={(event) => setFile(event.target.files?.[0] ?? null)} required />
          </label>
          <label className="stacked-label">
            未声明长度单位时按此单位解释
            <select value={unit} onChange={(event) => setUnit(event.target.value)}>
              {[["MM", "毫米 (mm)"], ["CM", "厘米 (cm)"], ["M", "米 (m)"], ["INCH", "英寸 (in)"], ["FT", "英尺 (ft)"]].map(([value, label]) =>
                <option key={value} value={value}>{label}</option>)}
            </select>
          </label>
          {project && <label className="check-label">
            <input type="checkbox" checked={append} onChange={(event) => setAppend(event.target.checked)} />
            加入当前项目（v{project.current_version}）
          </label>}
          <p className="muted small">原文件会随项目修订保存。单个 STEP 不超过 50 MiB；声明单位优先于此假设。</p>
        </div>
        <footer>
          <button className="secondary" type="button" onClick={onClose}>取消</button>
          <button className="primary" disabled={!file || !!busy}>
            <Upload size={14} />
            {append ? "导入并加入装配" : "从 STEP 新建项目"}
          </button>
        </footer>
      </form>
    </Modal>
  );
}
function JsonImportDialog({ onClose }: { onClose: () => void }) {
  const busy = useDesign((s) => s.busy),
    error = useDesign((s) => s.error),
    importJson = useDesign((s) => s.importJson);
  const [file, setFile] = useState<File | null>(null);
  return (
    <Modal title="导入 JSON 项目" onClose={onClose}>
      <form onSubmit={async (event) => {
        event.preventDefault();
        if (!file) return;
        await importJson(file);
        if (!useDesign.getState().error) onClose();
      }}>
        <div className="modal-content">
          <label className="stacked-label">
            项目 JSON 文件
            <input type="file" accept=".json,application/json"
              onChange={(event) => setFile(event.target.files?.[0] ?? null)} required />
          </label>
          <p className="muted small">选择此前导出的完整项目 JSON，将新建项目并重建模型。文件不超过 150 MiB。</p>
          {error && <p className="warning-text" role="alert">{error}</p>}
        </div>
        <footer>
          <button className="secondary" type="button" onClick={onClose}>取消</button>
          <button className="primary" disabled={!file || !!busy}>
            {busy ? <LoaderCircle size={14} className="spin" /> : <Upload size={14} />}
            {busy ? "导入并重建中" : "从 JSON 新建项目"}
          </button>
        </footer>
      </form>
    </Modal>
  );
}
function HistoryDialog({ onClose }: { onClose: () => void }) {
  const versions = useDesign((s) => s.versions),
    project = useDesign((s) => s.project)!,
    busy = useDesign((s) => s.busy),
    restore = useDesign((s) => s.restore);
  const [chosen, setChosen] = useState<number | null>(null);
  const [against, setAgainst] = useState(project.current_version),
    [differences, setDifferences] = useState<Difference[] | null>(null),
    [comparing, setComparing] = useState(false),
    [error, setError] = useState("");
  async function compare() {
    if (!chosen) return;
    setComparing(true);
    setError("");
    try {
      const [a, b] = await Promise.all([
        request(`/projects/${project.id}/versions/${chosen}`),
        request(`/projects/${project.id}/versions/${against}`),
      ]);
      setDifferences(compareProjects(parseProject(a), parseProject(b)));
    } catch (e) {
      setError(e instanceof Error ? e.message : "无法比较版本");
    } finally {
      setComparing(false);
    }
  }
  return (
    <Modal title="版本历史与比较" wide onClose={onClose}>
      <div className="modal-content history-content">
        <div>
          <p className="muted small">
            编辑修改先暂存；点击顶部“保存版本”后会统一生成一个修订。恢复历史会创建新版本，现有记录始终保留。
          </p>
          <div className="version-list">
            {[...versions]
              .sort((a, b) => b.version - a.version)
              .map((v) => (
                <button
                  key={v.version}
                  className={`version-row ${chosen === v.version ? "selected" : ""}`}
                  onClick={() => {
                    setChosen(v.version);
                    setDifferences(null);
                  }}
                >
                  <span className="version-number">v{v.version}</span>
                  <span>
                    <strong>{v.message}</strong>
                    <small>
                      {new Date(v.created_at).toLocaleString("zh-CN")}
                    </small>
                  </span>
                  {v.version === project.current_version && <em>当前</em>}
                </button>
              ))}
          </div>
        </div>
        <div className="version-comparison">
          <div className="version-compare-controls">
            <span>选中版本 →</span>
            <select
              aria-label="比较目标版本"
              value={against}
              onChange={(e) => {
                setAgainst(Number(e.target.value));
                setDifferences(null);
              }}
            >
              {versions.map((v) => (
                <option value={v.version} key={v.version}>
                  v{v.version}
                </option>
              ))}
            </select>
            <button
              className="secondary"
              disabled={!chosen || comparing}
              onClick={() => void compare()}
            >
              比较参数
            </button>
          </div>
          {error && <p className="warning-text">{error}</p>}
          {differences ? (
            <>
              {!differences.length ? (
                <p className="muted small">设计参数、依赖和需求没有变化。</p>
              ) : (
                <div className="table-scroll">
                  <table className="difference-table">
                    <thead>
                      <tr>
                        <th>参数路径</th>
                        <th>v{chosen}</th>
                        <th>v{against}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {differences.map((d) => (
                        <tr key={d.path}>
                          <td>{d.path}</td>
                          <td>{d.before}</td>
                          <td>{d.after}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          ) : (
            <p className="muted small">
              选择左侧历史版本，再选择目标版本，查看实际参数、特征依赖和需求差异。
            </p>
          )}
        </div>
      </div>
      <footer>
        <span className="muted small">恢复后可再次恢复任意历史版本</span>
        <button
          className="primary"
          disabled={!chosen || chosen === project.current_version || !!busy}
          onClick={async () => {
            if (chosen) {
              await restore(chosen);
              if (!useDesign.getState().error) onClose();
            }
          }}
        >
          <History size={14} />
          恢复选中版本
        </button>
      </footer>
    </Modal>
  );
}
const comparisonView: ViewOptions = {
  ...initialView,
  dimensions: true,
  axes: false,
};
function Candidates({ onClose }: { onClose: () => void }) {
  const run = useDesign((s) => s.optimization),
    project = useDesign((s) => s.project)!,
    busy = useDesign((s) => s.busy),
    tool = useDesign((s) => s.tool),
    analysisRun = useDesign((s) => s.analysisRun),
    staticRun = useDesign((s) => s.staticAnalysisRun);
  const [seed, setSeed] = useState(42),
    [count, setCount] = useState(6),
    [constrainDynamics, setConstrainDynamics] = useState(false),
    [constrainStatic, setConstrainStatic] = useState(false),
    [staticLimit, setStaticLimit] = useState(10),
    [selected, setSelected] = useState<Candidate | null>(null);
  const stale = !!run && run.design_version !== project.current_version;
  const currentFeatures = new Map(project.features.map((feature) => [feature.feature_id, feature]));
  const currentJoints = new Map(project.joints.map((joint) => [joint.joint_id, joint]));
  const currentDynamicsRun = analysisRun?.project_id === project.id && analysisRun.status === "completed"
    && !analysisRun.stale && analysisRun.design_version === project.current_version && analysisRun.result
    ? analysisRun : null;
  const currentStaticRun = staticRun?.project_id === project.id && staticRun.status === "completed"
    && !staticRun.stale && staticRun.design_version === project.current_version && staticRun.result
    ? staticRun : null;
  const staticNeedsDynamics = !!currentStaticRun?.request.dynamics_snapshot;
  const staticMatchesDynamics = !staticNeedsDynamics
    || currentDynamicsRun?.run_id === currentStaticRun?.request.dynamics_snapshot?.run_id;
  const candidateDynamicsRunId = (constrainDynamics || (constrainStatic && staticNeedsDynamics))
    ? currentDynamicsRun?.run_id : undefined;
  const selectedChangesDesign = !!selected && Object.entries(selected.variable_values).some(([path, value]) => {
    const parts = path.split(".");
    if (parts.length === 4 && parts[0] === "joint" && parts[2] === "drive" && parts[3] === "value")
      return currentJoints.get(parts[1])?.drive?.value !== value;
    const separator = path.lastIndexOf(".");
    const feature = currentFeatures.get(path.slice(0, separator));
    return !!feature && feature.parameters[path.slice(separator + 1)] !== value;
  });
  const solverConstrained = !!candidateDynamicsRunId || constrainStatic;
  return (
    <Modal title="参数方案探索" wide onClose={onClose}>
      <div className="modal-content">
        <div className="candidate-intro">
          <div>
            <span className="tiny-label">EXPLAINABLE SEARCH</span>
            <h3>先满足约束，再比较目标。</h3>
            <p>随机采样 {run ? Object.keys(run.variables).length : "当前"} 个尺寸、布局、柱筋与开孔参数。每个方案都执行实体生成和硬约束过滤。</p>
          </div>
          <div className="candidate-controls">
            <label>
              随机种子
              <input
                type="number"
                value={seed}
                onChange={(e) => setSeed(Number(e.target.value))}
              />
            </label>
            <label>
              方案数量
              <input
                type="number"
                min={2}
                max={solverConstrained ? 2 : 12}
                value={count}
                onChange={(e) => setCount(Number(e.target.value))}
              />
            </label>
            <button
              className="primary"
              disabled={
                !!busy ||
                !Number.isInteger(count) ||
                count < 2 ||
                count > (solverConstrained ? 2 : 12) ||
                !Number.isInteger(seed) ||
                (constrainStatic && (!Number.isFinite(staticLimit) || staticLimit <= 0))
              }
              onClick={() => {
                setSelected(null);
                void tool(
                  "generate_candidate",
                  {
                    seed,
                    count,
                    ...(candidateDynamicsRunId ? { dynamics_run_id: candidateDynamicsRunId } : {}),
                    ...(constrainStatic && currentStaticRun ? {
                      static_run_id: currentStaticRun.run_id,
                      static_max_von_mises_mpa: staticLimit,
                    } : {}),
                  },
                  "探索参数方案",
                );
              }}
            >
              <GitBranch size={14} />
              {busy ? "计算中…" : "生成方案"}
            </button>
          </div>
        </div>
        <div className="candidate-analysis-constraints">
          <label>
            <input type="checkbox" checked={constrainDynamics || (constrainStatic && staticNeedsDynamics)}
              disabled={!currentDynamicsRun || (constrainStatic && staticNeedsDynamics)}
              onChange={(event) => {
                setConstrainDynamics(event.target.checked);
                if (event.target.checked) setCount(2);
              }} />
            动力学硬约束：基于当前完成的 run 重跑候选，轨迹必须完整且无碰撞/近距
          </label>
          <label>
            <input type="checkbox" checked={constrainStatic} disabled={!currentStaticRun || !staticMatchesDynamics}
              onChange={(event) => {
                setConstrainStatic(event.target.checked);
                if (event.target.checked) {
                  setCount(2);
                  if (staticNeedsDynamics) setConstrainDynamics(true);
                } else if (staticNeedsDynamics) setConstrainDynamics(false);
              }} />
            静力硬约束：基于当前完成的 CalculiX run 重跑候选，最大 von Mises 不超过
            <input aria-label="静力最大 von Mises 限值（MPa）" type="number" min="0.001" step="0.1"
              value={staticLimit} disabled={!constrainStatic}
              onChange={(event) => setStaticLimit(Number(event.target.value))} /> MPa
          </label>
          {staticNeedsDynamics && (
            <p className="muted small">此静力 run 使用动力快照；选择它会同时要求对应动力轨迹通过约束。</p>
          )}
          {!currentDynamicsRun && !currentStaticRun && (
            <p className="muted small">需要仿真约束时，先完成当前设计修订的动力或静力分析，再勾选对应约束。</p>
          )}
          {solverConstrained && <p className="muted small">仿真约束最多搜索 2 个候选，共享 300 秒分析预算。</p>}
        </div>
        {stale && (
          <div className="notice">
            <TriangleAlert size={14} />
            当前设计已变化，请重新探索后再应用方案。
          </div>
        )}
        {run ? (
          <>
            <details className="candidate-method">
              <summary>评分权重与指标口径</summary>
              <p>
                权重：质量 {Math.round(run.objective_weights.mass * 100)}%、材料成本 {Math.round(run.objective_weights.cost * 100)}%、
                空间利用率 {Math.round(run.objective_weights.space * 100)}%、复杂度 {Math.round(run.objective_weights.complexity * 100)}%。
                评分越低越好；每项定义见下表。
              </p>
              <ul>
                {Object.entries(run.objective_definitions).map(([key, definition]) => (
                  <li key={key}><strong>{{
                    mass_g: "估算质量", cost: "材料成本", space_utilization: "空间利用率",
                    complexity: "特征复杂度", score: "综合评分",
                  }[key] ?? key}</strong>：{definition}</li>
                ))}
              </ul>
              <p>硬约束：{run.constraints.join("；")}</p>
            </details>
            <div className="table-scroll">
              <table className="candidate-table">
                <thead>
                  <tr>
                    <th>候选方案</th>
                    <th>外壳 L × W × H</th>
                    <th>壁厚</th>
                    <th>质量估算</th>
                    <th>材料成本</th>
                    <th>空间利用率</th>
                    <th>非器件特征数</th>
                    <th>评分 ↓</th>
                  </tr>
                </thead>
                <tbody>
                  {run.candidates.map((c, i) => (
                    <tr
                      key={c.candidate_id}
                      className={`${selected?.candidate_id === c.candidate_id ? "selected" : ""} ${!c.feasible ? "infeasible" : ""}`}
                      onClick={() => setSelected(c)}
                      tabIndex={0}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") setSelected(c);
                      }}
                    >
                      <td>
                        <span
                          className={`candidate-dot ${c.feasible ? "" : "failed"}`}
                        />
                        方案 {String(i + 1).padStart(2, "0")}
                        <small>{c.feasible ? "约束通过" : "未通过"}</small>
                      </td>
                      <td className="mono">
                        {["length", "width", "height"]
                          .map((k) => c.parameters[k]?.toFixed(1))
                          .join(" × ")}
                      </td>
                      <td className="mono">
                        {c.parameters.wall_thickness?.toFixed(2)}
                      </td>
                      <td>
                        {c.objectives.mass_g != null
                          ? `${c.objectives.mass_g.toFixed(1)} g`
                          : "—"}
                      </td>
                      <td>{c.objectives.cost?.toFixed(3) ?? "—"}</td>
                      <td>
                        {c.objectives.space_utilization != null
                          ? `${(c.objectives.space_utilization * 100).toFixed(1)}%`
                          : "—"}
                      </td>
                      <td>{c.objectives?.complexity ?? "—"}</td>
                      <td className="mono">
                        {c.feasible && c.score != null
                          ? c.score.toFixed(3)
                          : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="candidate-details">
              {selected?.geometry && project.geometry && (
                <Suspense fallback={<div className="candidate-viewports" role="status"><span className="candidate-viewports-loading">加载三维视图…</span></div>}>
                  <div className="candidate-viewports">
                    <Viewport
                      view={comparisonView}
                      preview={{
                        geometry: project.geometry,
                        features: project.features,
                        name: `当前模型 · v${project.current_version}`,
                      }}
                    />
                    <Viewport
                      view={comparisonView}
                      preview={{
                        geometry: selected.geometry,
                        features: project.features,
                        name: `选中方案 · ${selected.candidate_id}`,
                      }}
                    />
                  </div>
                </Suspense>
              )}
              {selected ? (
                <>
                  <div className="section-label">
                    选中方案检查 <span>{selected.candidate_id}</span>
                  </div>
                  {selected.failures.map((f, i) => (
                    <p className="warning-text" key={i}>
                      {f}
                    </p>
                  ))}
                  <div className="candidate-parameter-diff">
                    {Object.entries(selected.variable_values).map(([path, value]) => {
                      const parts = path.split(".");
                      const joint = parts.length === 4 && parts[0] === "joint"
                        && parts[2] === "drive" && parts[3] === "value" ? currentJoints.get(parts[1]) : null;
                      const separator = path.lastIndexOf(".");
                      const feature = currentFeatures.get(path.slice(0, separator));
                      const name = path.slice(separator + 1);
                      const currentValue = joint ? joint.drive?.value : feature?.parameters[name];
                      if (currentValue === value) return null;
                      return (
                        <span className="mono" key={path}>
                          {joint ? `关节 ${joint.name} 驱动值` : path}: {String(currentValue)} → {value.toFixed(3)}
                        </span>
                      );
                    })}
                  </div>
                  {(selected.analysis_results.dynamics || selected.analysis_results.static) && (
                    <div className="candidate-analysis-results">
                      {selected.analysis_results.dynamics && (
                        <p>Chrono：{selected.analysis_results.dynamics.status}
                          {selected.analysis_results.dynamics.checked_sample_count != null
                            ? ` · 已检查 ${selected.analysis_results.dynamics.checked_sample_count} 个采样点` : ""}
                          {selected.analysis_results.dynamics.error ? ` · ${selected.analysis_results.dynamics.error}` : ""}
                        </p>
                      )}
                      {selected.analysis_results.static && (
                        <p>CalculiX：{selected.analysis_results.static.status}
                          {selected.analysis_results.static.maximum_von_mises_mpa != null
                            ? ` · ${selected.analysis_results.static.maximum_von_mises_mpa.toFixed(3)} / ${selected.analysis_results.static.limit_mpa} MPa` : ""}
                          {selected.analysis_results.static.error ? ` · ${selected.analysis_results.static.error}` : ""}
                        </p>
                      )}
                    </div>
                  )}
                  <CheckList
                    checks={selected.checks.filter((c) => c.status !== "pass")}
                    compact
                  />
                </>
              ) : (
                <p className="muted small">
                  选择一行查看约束与诊断；各项估算可独立比较。
                </p>
              )}
            </div>
            <p className="muted small">
              v{run.design_version} · 种子 {run.seed} ·
              随机采样。成本单位随材料单价设置；未优化强度、翘曲或热性能。
            </p>
          </>
        ) : (
          <div className="candidate-empty">
            <GitBranch size={30} />
            <p>选择随机种子，生成可复现的设计方案。</p>
            <small>当前参数作为基准；不可行方案不参与评分。</small>
          </div>
        )}
      </div>
      <footer>
        <span className="muted small">应用候选会立即作为一次明确的版本提交</span>
        <button
          className="primary"
          disabled={!selected?.feasible || !selectedChangesDesign || stale || !!busy}
          onClick={async () => {
            if (selected && run) {
              await tool(
                "apply_candidate",
                {
                  run_id: run.run_id,
                  candidate_id: selected.candidate_id,
                },
                "应用候选方案",
              );
              if (!useDesign.getState().error) onClose();
            }
          }}
        >
          应用选中方案
        </button>
      </footer>
    </Modal>
  );
}
function AgentConfig({
  onClose,
  onMode,
}: {
  onClose: () => void;
  onMode: (mode: string) => void;
}) {
  const [draft, setDraft] = useState({
    mode: "local",
    base_url: "https://api.openai.com/v1",
    model: "",
    temperature: 0.2,
    api_key: "",
  });
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [hasKey, setHasKey] = useState(false);
  useEffect(() => {
    void request("/agent/config")
      .then((raw) => {
        const c = configSchema.parse(raw);
        setDraft((d) => ({
          ...d,
          mode: c.mode || "local",
          temperature: c.temperature,
          base_url: c.base_url || "",
          model: c.model || "",
        }));
        setHasKey(c.api_key_configured);
      })
      .catch((e) => setError(e instanceof Error ? e.message : "配置加载失败"));
  }, []);
  return (
    <Modal title="设计助手设置" onClose={onClose}>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          setError("");
          try {
            const payload = { ...draft };
            if (!payload.api_key)
              delete (payload as Partial<typeof payload>).api_key;
            await request("/agent/config", {
              method: "PUT",
              body: JSON.stringify(payload),
            });
            onMode(draft.mode);
            onClose();
          } catch (e) {
            setError(e instanceof Error ? e.message : "配置保存失败");
          } finally {
            setBusy(false);
          }
        }}
      >
        <div className="modal-content">
          <label className="stacked-label">
            执行模式
            <select
              value={draft.mode}
              onChange={(e) =>
                setDraft((d) => ({ ...d, mode: e.target.value }))
              }
            >
              <option value="local">本地命令解析 · 非大模型</option>
              <option value="openai_compatible">OpenAI 兼容工具调用模型</option>
            </select>
          </label>
          {draft.mode !== "local" && (
            <>
              <label className="stacked-label">
                API Base URL
                <input
                  type="url"
                  required
                  placeholder="https://api.example.com/v1"
                  value={draft.base_url}
                  onChange={(e) =>
                    setDraft((d) => ({ ...d, base_url: e.target.value }))
                  }
                />
              </label>
              <label className="stacked-label">
                模型名称
                <input
                  required
                  value={draft.model}
                  onChange={(e) =>
                    setDraft((d) => ({ ...d, model: e.target.value }))
                  }
                />
              </label>
              <label className="stacked-label">
                Temperature
                <input
                  type="number"
                  step="0.1"
                  min="0"
                  max="2"
                  value={draft.temperature}
                  onChange={(e) =>
                    setDraft((d) => ({
                      ...d,
                      temperature: Number(e.target.value),
                    }))
                  }
                />
              </label>
              <label className="stacked-label">
                API 密钥
                <input
                  type="password"
                  autoComplete="new-password"
                  placeholder={
                    hasKey ? "已保存凭据；留空保留" : "仅保存到本机服务端"
                  }
                  value={draft.api_key}
                  onChange={(e) =>
                    setDraft((d) => ({ ...d, api_key: e.target.value }))
                  }
                />
              </label>
              <p className="muted small">
                模型将收到设计上下文。请使用可信端点；凭据不写入项目和操作日志。
              </p>
            </>
          )}
          <div className="notice">
            <ShieldCheck size={15} />
            <span>
              设计修改仍通过同一套受控工具，执行参数、权限和版本检查。
            </span>
          </div>
          {error && (
            <p role="alert" className="warning-text">
              {error}
            </p>
          )}
        </div>
        <footer>
          <button className="secondary" type="button" onClick={onClose}>
            取消
          </button>
          <button className="primary" disabled={busy}>
            保存设置
          </button>
        </footer>
      </form>
    </Modal>
  );
}

function AuthGate({
  setupRequired,
  connected,
  busy,
  error,
  onSubmit,
}: {
  setupRequired: boolean;
  connected: boolean;
  busy: boolean;
  error: string | null;
  onSubmit: (username: string, password: string) => Promise<void>;
}) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  return (
    <main className="auth-gate">
      <form className="auth-card" onSubmit={(event) => {
        event.preventDefault();
        void onSubmit(username, password);
      }}>
        <span className="brand-mark"><Box size={25} strokeWidth={1.6} /></span>
        <strong>{setupRequired ? "创建项目管理员" : "登录结构设计平台"}</strong>
        {setupRequired && <p>首次启动先创建管理员账户。密码至少 12 位。</p>}
        <label className="stacked-label">
          用户名
          <input required minLength={3} maxLength={32} autoComplete="username" value={username} onChange={(event) => setUsername(event.target.value)} />
        </label>
        <label className="stacked-label">
          密码
          <input required minLength={setupRequired ? 12 : 1} maxLength={256} type="password" autoComplete={setupRequired ? "new-password" : "current-password"} value={password} onChange={(event) => setPassword(event.target.value)} />
        </label>
        {error && <p className="warning-text" role="alert">{error}</p>}
        {!connected && <p className="warning-text" role="status">无法连接本机设计服务。</p>}
        <button className="primary" disabled={busy || !connected}>
          {busy ? <LoaderCircle size={15} className="spin" /> : <ShieldCheck size={15} />}
          {setupRequired ? "创建管理员并登录" : "登录"}
        </button>
      </form>
    </main>
  );
}

type ManagementPageName = "workbench" | "projects" | "users";
const memberSchema = z.array(z.object({ id: z.string(), username: z.string(), role: z.enum(["owner", "editor", "viewer"]) }));
const accountSchema = z.array(z.object({ id: z.string(), username: z.string(), is_admin: z.boolean() }).passthrough());
const assignableUserSchema = z.array(z.object({ id: z.string(), username: z.string() }));

function ManagementHeader({ page, onPage }: { page: ManagementPageName; onPage: (page: ManagementPageName) => void }) {
  const state = useDesign();
  return <header className="app-header management-header">
    <a className="brand" href="/" onClick={(event) => { event.preventDefault(); onPage("workbench"); }}>
      <span className="brand-mark"><Box size={25} strokeWidth={1.6} /></span>
      <strong>构形<span>FORM / ENGINEERING</span></strong>
    </a>
    <nav className="management-nav" aria-label="管理页面">
      <button className={page === "projects" ? "active" : ""} onClick={() => onPage("projects")}><FolderOpen size={14} />项目管理</button>
      {state.user?.is_admin && <button className={page === "users" ? "active" : ""} onClick={() => onPage("users")}><Users size={14} />用户管理</button>}
      <a className="manual-nav-link" href="/manual.html" target="_blank" rel="noreferrer" aria-label="使用手册" title="使用手册"><FileText size={14} />使用手册</a>
    </nav>
    <div className="header-actions">
      <button className="header-button" onClick={() => onPage("workbench")}><ChevronRight size={14} />工作台</button>
      <span className="user-chip">{state.user?.username}</span>
      <button className="icon-button" title="退出登录" aria-label="退出登录" disabled={!!state.busy} onClick={() => void state.logout()}><LogOut size={15} /></button>
    </div>
  </header>;
}

function ProjectManagementPage({ onPage, onOpenProject }: {
  onPage: (page: ManagementPageName) => void;
  onOpenProject: (id: string) => Promise<void>;
}) {
  const state = useDesign();
  const [projects, setProjects] = useState<ProjectManagementSummary[]>([]);
  const [selectedId, setSelectedId] = useState(state.project?.id ?? "");
  const [members, setMembers] = useState<z.infer<typeof memberSchema>>([]);
  const [assignableUsers, setAssignableUsers] = useState<z.infer<typeof assignableUserSchema>>([]);
  const [memberUsername, setMemberUsername] = useState("");
  const [memberRole, setMemberRole] = useState<"editor" | "viewer">("editor");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [workingId, setWorkingId] = useState("");
  async function reloadProjects() {
    setLoading(true);
    try {
      const list = z.array(projectManagementSummarySchema).parse(await request("/project-management"));
      setProjects(list);
      setSelectedId((current) => list.some((project) => project.id === current) ? current : list[0]?.id ?? "");
      setError("");
    } catch (cause) { setError(cause instanceof Error ? cause.message : "无法读取项目列表"); }
    finally { setLoading(false); }
  }
  useEffect(() => { void reloadProjects(); }, [state.user?.id]);
  const selectedProject = projects.find((project) => project.id === selectedId);
  const canManageSelected = !!state.user?.is_admin || selectedProject?.role === "owner";
  useEffect(() => {
    let cancelled = false;
    setMemberUsername("");
    if (!selectedProject || !canManageSelected) { setMembers([]); setAssignableUsers([]); return; }
    void Promise.all([
      request(`/projects/${encodeURIComponent(selectedProject.id)}/members`),
      request(`/projects/${encodeURIComponent(selectedProject.id)}/assignable-users`),
    ])
      .then(([memberResponse, userResponse]) => {
        if (!cancelled) {
          setMembers(memberSchema.parse(memberResponse));
          setAssignableUsers(assignableUserSchema.parse(userResponse));
        }
      })
      .catch((cause: unknown) => { if (!cancelled) setError(cause instanceof Error ? cause.message : "无法读取项目成员"); });
    return () => { cancelled = true; };
  }, [selectedProject?.id, canManageSelected]);
  const activeTask = (projectId: string) => state.activeTaskProjectId === projectId && ["queued", "running"].includes(state.taskStatus ?? "");
  const blockedByLocalState = (projectId: string) => !!state.busy || (state.project?.id === projectId && (state.pendingChanges.length > 0 || activeTask(projectId)));
  async function changeArchive(project: ProjectManagementSummary, archived: boolean) {
    const action = archived ? "归档" : "恢复";
    if (archived && !window.confirm(`归档“${project.name}”？归档后项目会从工作项目列表隐藏，可随时恢复。`)) return;
    setWorkingId(project.id);
    try {
      await request(`/projects/${encodeURIComponent(project.id)}/archive`, { method: "PATCH", body: JSON.stringify({ archived }) });
      if (state.project?.id === project.id && !state.unloadProject())
        setError(`项目已${action}，但当前工作台状态仍在使用；关闭任务或处理待保存修改后重新打开管理页。`);
      await Promise.all([state.refreshProjects(), reloadProjects()]);
    } catch (cause) { setError(cause instanceof Error ? cause.message : `${action}项目失败`); }
    finally { setWorkingId(""); }
  }
  async function deleteProject(project: ProjectManagementSummary) {
    if (!window.confirm(`永久删除“${project.name}”及其全部版本、操作记录、分析结果和文件？此操作无法撤销。`)) return;
    setWorkingId(project.id);
    try {
      const result = z.object({ deleted: z.literal(true), artifact_cleanup_pending: z.boolean() }).parse(
        await request(`/projects/${encodeURIComponent(project.id)}`, { method: "DELETE" }),
      );
      if (state.project?.id === project.id && !state.unloadProject())
        setError("项目已删除，但当前工作台状态仍在使用；请返回后刷新页面。");
      if (selectedId === project.id) setSelectedId("");
      await Promise.all([state.refreshProjects(), reloadProjects()]);
      if (result.artifact_cleanup_pending) setError("项目已删除，但部分工程文件未能清理；请检查服务端存储权限。");
    } catch (cause) { setError(cause instanceof Error ? cause.message : "删除项目失败"); }
    finally { setWorkingId(""); }
  }
  async function saveMember(event: FormEvent) {
    event.preventDefault();
    if (!selectedProject) return;
    try {
      await request(`/projects/${encodeURIComponent(selectedProject.id)}/members`, { method: "PUT", body: JSON.stringify({ username: memberUsername, role: memberRole }) });
      setMemberUsername(""); setError("");
      const [memberResponse, userResponse] = await Promise.all([
        request(`/projects/${encodeURIComponent(selectedProject.id)}/members`),
        request(`/projects/${encodeURIComponent(selectedProject.id)}/assignable-users`),
      ]);
      setMembers(memberSchema.parse(memberResponse));
      setAssignableUsers(assignableUserSchema.parse(userResponse));
    } catch (cause) { setError(cause instanceof Error ? cause.message : "更新成员失败"); }
  }
  async function removeMember(username: string) {
    if (!selectedProject) return;
    try {
      await request(`/projects/${encodeURIComponent(selectedProject.id)}/members/${encodeURIComponent(username)}`, { method: "DELETE" });
      const [memberResponse, userResponse] = await Promise.all([
        request(`/projects/${encodeURIComponent(selectedProject.id)}/members`),
        request(`/projects/${encodeURIComponent(selectedProject.id)}/assignable-users`),
      ]);
      setMembers(memberSchema.parse(memberResponse));
      setAssignableUsers(assignableUserSchema.parse(userResponse));
    } catch (cause) { setError(cause instanceof Error ? cause.message : "移除成员失败"); }
  }
  const projectRows = (archived: boolean) => projects.filter((project) => !!project.archived_at === archived).map((project) => {
    const canManage = !!state.user?.is_admin || project.role === "owner";
    const blocked = blockedByLocalState(project.id);
    return <article key={project.id} className={`management-project-row ${selectedId === project.id ? "selected" : ""}`}>
      <button className="management-project-select" onClick={() => setSelectedId(project.id)}>
        <strong>{project.name}</strong>
        <span>v{project.current_version} · {project.role === "admin" ? "管理员" : project.role === "owner" ? "所有者" : project.role === "editor" ? "编辑者" : "查看者"}</span>
      </button>
      <div className="management-project-actions">
        {!archived && <button className="secondary" disabled={!!state.busy} onClick={() => void onOpenProject(project.id)}>打开</button>}
        {canManage && <button className="text-button" disabled={blocked || workingId === project.id} onClick={() => void changeArchive(project, !archived)}>
          {archived ? <RotateCcw size={13} /> : <FolderOpen size={13} />}{archived ? "恢复" : "归档"}
        </button>}
        {canManage && <button className="danger" disabled={blocked || workingId === project.id} onClick={() => void deleteProject(project)}><Trash2 size={13} />删除</button>}
      </div>
    </article>;
  });
  return <div className="management-shell">
    <ManagementHeader page="projects" onPage={onPage} />
    <main className="management-content">
      <div className="management-title"><h1>项目管理</h1></div>
      {error && <p className="warning-text management-error" role="alert">{error}</p>}
      <div className="project-management-layout">
        <section className="management-panel management-project-list">
          <div className="management-panel-heading"><strong>项目</strong><span>{projects.length}</span></div>
          <div className="management-project-group"><div className="management-group-label">工作项目</div>
            {loading ? <p className="muted small">正在读取…</p> : projectRows(false)}
            {!loading && !projects.some((project) => !project.archived_at) && <p className="muted small">没有工作项目。</p>}
          </div>
          <div className="management-project-group"><div className="management-group-label">已归档</div>
            {!loading && projectRows(true)}
            {!loading && !projects.some((project) => !!project.archived_at) && <p className="muted small">没有已归档项目。</p>}
          </div>
        </section>
        <section className="management-panel management-project-details">
          {selectedProject ? <>
            <div className="management-panel-heading"><div><span>{selectedProject.archived_at ? "已归档项目" : "工作项目"}</span><strong>{selectedProject.name}</strong></div><span>v{selectedProject.current_version}</span></div>
            <button className="secondary management-open-button" disabled={!!selectedProject.archived_at || !!state.busy} onClick={() => void onOpenProject(selectedProject.id)}>
              {selectedProject.archived_at ? "请先恢复项目再打开" : "打开项目"}
            </button>
            <div className="management-section-heading"><strong>成员与权限</strong><span>所有者 / 编辑者 / 查看者</span></div>
            {!canManageSelected ? <p className="muted small">只有项目所有者或管理员可以分配项目权限。</p> : <>
              <form className="management-member-form" onSubmit={saveMember}>
                <select required aria-label="项目成员" value={memberUsername} onChange={(event) => setMemberUsername(event.target.value)} disabled={!!selectedProject.archived_at || !!state.busy || !assignableUsers.length}>
                  <option value="">选择用户</option>
                  {assignableUsers.map((account) => <option key={account.id} value={account.username}>{account.username}</option>)}
                </select>
                <select aria-label="项目角色" value={memberRole} onChange={(event) => setMemberRole(event.target.value as "editor" | "viewer")} disabled={!!selectedProject.archived_at || !!state.busy}>
                  <option value="editor">编辑者</option><option value="viewer">查看者</option>
                </select>
                <button className="primary" disabled={!!selectedProject.archived_at || !!state.busy || !memberUsername}><UserPlus size={14} />添加或更新</button>
              </form>
              {!assignableUsers.length && <p className="muted small">没有可分配的普通账户；请先在用户管理中创建。</p>}
              <ul className="access-list management-member-list">{members.map((member) => <li key={member.id}>
                <span>{member.username}</span><small>{member.role === "owner" ? "所有者" : member.role === "editor" ? "编辑者" : "查看者"}</small>
                {member.role !== "owner" && <button className="text-button" disabled={!!selectedProject.archived_at || !!state.busy} onClick={() => void removeMember(member.username)}>移除</button>}
              </li>)}</ul>
              {!!selectedProject.archived_at && <p className="muted small">恢复项目后可调整成员权限。</p>}
            </>}
          </> : <p className="muted small">选择一个项目查看成员权限。</p>}
        </section>
      </div>
    </main>
  </div>;
}

function UserManagementPage({ onPage }: { onPage: (page: ManagementPageName) => void }) {
  const state = useDesign();
  const [accounts, setAccounts] = useState<{ id: string; username: string; is_admin: boolean }[]>([]);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [resetTarget, setResetTarget] = useState<{ id: string; username: string } | null>(null);
  const [resetDraft, setResetDraft] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(true);
  const [workingId, setWorkingId] = useState("");
  async function reload() {
    setLoading(true);
    try { setAccounts(accountSchema.parse(await request("/admin/users"))); setError(""); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "无法读取用户列表"); }
    finally { setLoading(false); }
  }
  useEffect(() => { void reload(); }, [state.user?.id]);
  async function createAccount(event: FormEvent) {
    event.preventDefault();
    try {
      await request("/admin/users", { method: "POST", body: JSON.stringify({ username, password }) });
      setUsername(""); setPassword(""); setNotice(""); await reload();
    } catch (cause) { setError(cause instanceof Error ? cause.message : "创建账户失败"); }
  }
  async function resetAccountPassword(event: FormEvent) {
    event.preventDefault();
    if (!resetTarget) return;
    setWorkingId(resetTarget.id);
    try {
      await request(`/admin/users/${encodeURIComponent(resetTarget.id)}/password`, {
        method: "PUT", body: JSON.stringify({ password: resetDraft }),
      });
      setError(""); setNotice(`${resetTarget.username} 的密码已重置，其它登录会话已撤销。`);
      setResetTarget(null); setResetDraft("");
    } catch (cause) { setError(cause instanceof Error ? cause.message : "重置密码失败"); }
    finally { setWorkingId(""); }
  }
  async function deleteAccount(account: { id: string; username: string }) {
    if (!window.confirm(`删除用户“${account.username}”？这会移除其项目成员权限，并永久删除该用户的设计任务/对话和分析记录。项目操作审计中的历史署名会保留。其拥有项目或运行中任务会阻止删除。`)) return;
    setWorkingId(account.id);
    setNotice("");
    try {
      const result = z.object({ deleted: z.literal(true), artifact_cleanup_pending: z.boolean() }).parse(
        await request(`/admin/users/${encodeURIComponent(account.id)}`, { method: "DELETE" }),
      );
      await reload();
      if (result.artifact_cleanup_pending) setError("账户已删除，但部分附件未能清理；请检查服务端存储权限。");
    } catch (cause) { setError(cause instanceof Error ? cause.message : "删除账户失败"); }
    finally { setWorkingId(""); }
  }
  return <div className="management-shell">
    <ManagementHeader page="users" onPage={onPage} />
    <main className="management-content users-management-content">
      <div className="management-title"><h1>用户管理</h1></div>
      {error && <p className="warning-text management-error" role="alert">{error}</p>}
      {notice && <p className="notice" role="status">{notice}</p>}
      <div className="users-management-layout">
        <section className="management-panel users-create-panel">
          <div className="management-panel-heading"><strong>创建账户</strong></div>
          <form className="users-create-form" onSubmit={createAccount}>
            <label className="stacked-label">用户名<input required minLength={3} maxLength={32} value={username} onChange={(event) => setUsername(event.target.value)} /></label>
            <label className="stacked-label">初始密码<input required minLength={12} maxLength={256} type="password" autoComplete="new-password" value={password} onChange={(event) => setPassword(event.target.value)} /></label>
            <p className="muted small">密码至少 12 位。用户创建后，需在项目管理中授予项目角色。</p>
            <button className="primary" disabled={!!state.busy}><UserPlus size={14} />创建账户</button>
          </form>
        </section>
        <section className="management-panel users-list-panel">
          <div className="management-panel-heading"><strong>账户</strong><span>{accounts.length}</span></div>
          {loading ? <p className="muted small">正在读取…</p> : <ul className="access-list management-user-list">
            {accounts.map((account) => <li key={account.id}>
              <span>{account.username}</span><small>{account.is_admin ? "管理员" : "普通账户"}</small>
              {account.is_admin ? <small>受保护</small> : <div className="management-user-actions">
                <button className="text-button" disabled={!!state.busy || workingId === account.id}
                  onClick={() => { setResetTarget(account); setResetDraft(""); setError(""); setNotice(""); }}><RotateCcw size={12} />重置密码</button>
                <button className="danger" disabled={!!state.busy || workingId === account.id}
                  onClick={() => void deleteAccount(account)}><Trash2 size={12} />删除</button>
              </div>}
            </li>)}
          </ul>}
        </section>
      </div>
    </main>
    {resetTarget && <Modal title={`重置 ${resetTarget.username} 的密码`} onClose={() => setResetTarget(null)}>
      <form onSubmit={resetAccountPassword}>
        <div className="modal-content">
          <label className="stacked-label">新密码<input autoFocus required minLength={12} maxLength={256} type="password" autoComplete="new-password" value={resetDraft} onChange={(event) => setResetDraft(event.target.value)} /></label>
          <p className="muted small">至少 12 位。该用户的其它登录会话会立即撤销。</p>
          {error && <p className="warning-text" role="alert">{error}</p>}
        </div>
        <footer>
          <button type="button" className="secondary" onClick={() => setResetTarget(null)}>取消</button>
          <button className="primary" disabled={!!state.busy || workingId === resetTarget.id}><ShieldCheck size={14} />重置密码</button>
        </footer>
      </form>
    </Modal>}
  </div>;
}
export function DrawingAnnotationsDialog({ project, topologySelection, onClose }: {
  project: Project; topologySelection: TopologySelection | null; onClose: () => void;
}) {
  const state = useDesign();
  const sources = currentHistorySources(project, state.pendingChanges);
  const [targetMode, setTargetMode] = useState<"feature_parameter" | "sketch_constraint" | "brep_reference">(
    topologySelection ? "brep_reference" : "feature_parameter",
  ),
    [featureId, setFeatureId] = useState(sources.features[0]?.feature_id ?? ""),
    [parameter, setParameter] = useState(""),
    [sketchId, setSketchId] = useState(""),
    [constraintId, setConstraintId] = useState(""),
    [kind, setKind] = useState<DrawingAnnotation["kind"]>("linear"),
    [symbol, setSymbol] = useState<NonNullable<DrawingAnnotation["symbol"]>>("parallelism"),
    [value, setValue] = useState("0.1"),
    [datumId, setDatumId] = useState(""),
    [sourceKind, setSourceKind] = useState<DrawingAnnotation["source_kind"]>("user_instruction"),
    [sourceReference, setSourceReference] = useState("");
  const feature = sources.features.find((item) => item.feature_id === featureId),
    angularParameters = new Set(["draft_angle", "angle_degrees"]),
    parameters = Object.entries(feature?.parameters ?? {}).filter(([name, current]) =>
      typeof current === "number" && Number.isFinite(current) && name !== "count"
      && (kind === "angular" ? angularParameters.has(name) : !angularParameters.has(name))),
    selectedParameter = parameters.some(([name]) => name === parameter) ? parameter : parameters[0]?.[0] ?? "",
    sketchTargets = sources.sketches.flatMap((sketch) => {
      const drivingConstraints = sketch.constraints.filter((item) => item.driving),
        profile = sketch.entities.filter((entity) => !entity.construction),
        consumers = sources.features.filter((item) => (item.type === "cut" || item.type === "hole")
          && item.parameters.sketch_id === sketch.sketch_id),
        consumer = consumers.length === 1 ? consumers[0] : undefined,
        cnc = !!consumer && project.part_definitions.find((part) => part.definition_id === consumer.target_definition_id)
          ?.manufacturing?.process === "cnc",
        lines = profile.length === 4 && profile.every((entity) => entity.type === "line"),
        lineEntities = new Map(profile.filter((entity) => entity.type === "line")
          .map((entity) => [entity.entity_id, entity])),
        dimensionConstraints = drivingConstraints.length > 0 && drivingConstraints.every((item) =>
          (item.kind === "length" || item.kind === "distance" || item.kind === "angle" || item.kind === "orientation")
          && item.value !== null),
        angleMatches = (constraint: typeof sketch.constraints[number]) => {
          if (constraint.kind !== "angle" || constraint.entity_ids.length !== 2 || constraint.value === null) return false;
          const [first, second] = constraint.entity_ids.map((id) => lineEntities.get(id));
          if (!first || !second) return false;
          const shared = [first.start, first.end].flatMap((a) => [second.start, second.end]
            .filter((b) => Math.hypot(a[0] - b[0], a[1] - b[1]) <= 1e-7));
          if (shared.length !== 1) return false;
          const v1 = [first.end[0] - first.start[0], first.end[1] - first.start[1]],
            v2 = [second.end[0] - second.start[0], second.end[1] - second.start[1]];
          // Match CadQuery's signed angle from the second line back to the first.
          const degrees =
            Math.atan2(v2[0] * v1[1] - v2[1] * v1[0], v1[0] * v2[0] + v1[1] * v2[1]) * 180 / Math.PI,
            difference = (degrees - constraint.value + 540) % 360 - 180;
          return Math.abs(difference) <= 1e-5;
        },
        orientationMatches = (constraint: typeof sketch.constraints[number]) => {
          if (constraint.kind !== "orientation" || constraint.value === null
            || Math.abs(constraint.value) >= 360 - 1e-8) return false;
          const line = lineEntities.get(constraint.entity_ids[0]);
          if (!line) return false;
          const degrees = Math.atan2(line.end[1] - line.start[1], line.end[0] - line.start[0]) * 180 / Math.PI,
            difference = (degrees - constraint.value + 540) % 360 - 180;
          return Math.abs(difference) <= 1e-5;
        },
        circle = profile.length === 1 && profile[0].type === "circle" ? profile[0] : undefined,
        arc = profile.length === 2 ? profile.find((entity) => entity.type === "arc") : undefined,
        chord = profile.length === 2 ? profile.find((entity) => entity.type === "line") : undefined,
        joins = drivingConstraints.filter((item) => item.kind === "coincident"),
        radialValue = (item: SketchConstraint) => item.value === null ? null : item.value / (item.kind === "diameter" ? 2 : 1),
        arcDimensions = drivingConstraints.filter((item) => item.kind === "radius" || item.kind === "diameter" || item.kind === "arc_angle"),
        arcDimensionProfile = !!arc && !!chord && drivingConstraints.length === 2 + arcDimensions.length
          && joins.length === 2 && arcDimensions.length > 0 && arcDimensions.length <= 2
          && new Set(arcDimensions.map((item) => item.kind === "diameter" ? "radius" : item.kind)).size === arcDimensions.length
          && arcDimensions.every((item) => item.entity_ids[0] === arc.entity_id && item.value !== null)
          && joins.every((item) => item.entity_ids.length === 2
            && item.entity_ids.includes(arc.entity_id) && item.entity_ids.includes(chord.entity_id))
          && ((Math.hypot(arc.start[0] - chord.start[0], arc.start[1] - chord.start[1]) <= 1e-7
            && Math.hypot(arc.end[0] - chord.end[0], arc.end[1] - chord.end[1]) <= 1e-7)
            || (Math.hypot(arc.start[0] - chord.end[0], arc.start[1] - chord.end[1]) <= 1e-7
              && Math.hypot(arc.end[0] - chord.start[0], arc.end[1] - chord.start[1]) <= 1e-7));
      if (sketch.plane !== "XY" || !cnc) return [];
      return drivingConstraints.filter((constraint) => {
        if ((constraint.kind === "horizontal_distance" || constraint.kind === "vertical_distance")
          && constraint.value !== null && consumer?.type === "cut"
          && profile.length >= 3 && lineEntities.size === profile.length
          && constraint.entity_ids.length === 2)
          return constraint.entity_ids.every((id) => lineEntities.has(id));
        if (lines && dimensionConstraints && consumer?.type === "cut" && constraint.kind === "length")
          return profile.some((entity) => entity.entity_id === constraint.entity_ids[0]);
        if (lines && dimensionConstraints && consumer?.type === "cut" && constraint.kind === "distance"
          && constraint.entity_ids.length === 2) {
          const positions = constraint.positions ?? [1, 0];
          const points = constraint.entity_ids.map((id, index) => {
            const line = lineEntities.get(id), position = positions[index];
            return line?.start.map((value, axis) => value + position * (line.end[axis] - value));
          });
          if (!points[0] || !points[1]) return false;
          const dx = points[0][0] - points[1][0], dy = points[0][1] - points[1][1];
          return Math.abs(Math.hypot(dx, dy) - constraint.value!) <= Math.max(1e-4, constraint.value! * 1e-7)
            && (Math.abs(dx) <= 1e-7 || Math.abs(dy) <= 1e-7);
        }
        if (lines && dimensionConstraints && consumer?.type === "cut" && constraint.kind === "angle")
          return angleMatches(constraint);
        if (lines && dimensionConstraints && consumer?.type === "cut" && constraint.kind === "orientation")
          return orientationMatches(constraint);
        if (circle && (constraint.kind === "radius" || constraint.kind === "diameter") && constraint.value !== null)
          return constraint.entity_ids[0] === circle.entity_id && drivingConstraints.length > 0
            && drivingConstraints.every((item) => (item.kind === "radius" || item.kind === "diameter")
              && item.entity_ids[0] === circle.entity_id && item.value !== null
              && Math.abs(radialValue(item)! - radialValue(constraint)!) <= Math.max(1e-4, radialValue(constraint)! * 1e-7));
        return !!arcDimensionProfile && !!arc && consumer?.type === "cut"
          && (constraint.kind === "radius" || constraint.kind === "diameter" || constraint.kind === "arc_angle") && constraint.value !== null
          && constraint.entity_ids[0] === arc.entity_id;
      })
        .map((constraint) => ({ sketch, constraint, feature: consumers[0] }));
    }),
    sketchOptions = [...new Map(sketchTargets.map((item) => [item.sketch.sketch_id, item.sketch])).values()],
    selectedSketch = sketchOptions.find((item) => item.sketch_id === sketchId) ?? sketchOptions[0],
    sketchConstraints = sketchTargets.filter((item) => item.sketch.sketch_id === selectedSketch?.sketch_id),
    selectedSketchTarget = sketchConstraints.find((item) => item.constraint.constraint_id === constraintId)
      ?? sketchConstraints[0],
    targetFeature = targetMode === "sketch_constraint" ? selectedSketchTarget?.feature : feature,
    topologyInstance = topologySelection && project.instances.find((item) => item.instance_id === topologySelection.partId),
    definition = targetMode === "brep_reference"
      ? project.part_definitions.find((item) => item.definition_id === topologyInstance?.definition_id
        || item.source_part_id === topologySelection?.partId)
      : project.part_definitions.find((item) => item.definition_id === targetFeature?.target_definition_id),
    datums = definition?.datums.filter((item) => item.status === "valid"
      && (!item.topology_source || !item.topology_source.topology_origin && item.topology_source.design_version === project.current_version)) ?? [],
    annotationKind = targetMode === "brep_reference" && (topologySelection?.reference.kind === "vertex" || topologySelection?.edgePoint) ? "linear"
      : targetMode === "sketch_constraint"
      ? selectedSketchTarget?.constraint.kind === "angle" || selectedSketchTarget?.constraint.kind === "arc_angle"
        || selectedSketchTarget?.constraint.kind === "orientation"
        ? "angular" : "linear" : kind,
    requiresDatum = annotationKind === "geometric" && symbol !== "flatness",
    topologyReference = topologySelection && sources.instances.some((instance) => instance.instance_id === topologySelection.partId)
      ? topologySelection.reference : undefined,
    derivedValid = !topologySelection?.edgePoint || !!derivedPointInDefinition(project, topologySelection);

  return (
    <Modal title="图纸公差与 GD&T" onClose={onClose}>
      <div className="modal-content">
        <p className="drawing-annotation-note">记录你明确提供的值与来源；可引用特征参数、CNC 草图尺寸约束或当前修订中唯一可选的 B-rep 面、边或顶点。顶点及派生端点、圆心只支持线性位置公差。不自动推断或验算制造要求。</p>
        <form onSubmit={async (event) => {
          event.preventDefault();
          if (targetMode === "feature_parameter" && !selectedParameter) return;
          if (targetMode === "sketch_constraint" && !selectedSketchTarget) return;
          if (targetMode === "brep_reference" && (!topologySelection || !topologyReference?.selectable
            || topologySelection.designVersion !== project.current_version || !derivedValid)) return;
          const target = targetMode === "feature_parameter"
            ? { feature_id: featureId, parameter: selectedParameter }
            : targetMode === "sketch_constraint"
              ? { sketch_id: selectedSketchTarget!.sketch.sketch_id,
                  constraint_id: selectedSketchTarget!.constraint.constraint_id }
              : { brep_part_id: topologySelection!.partId,
                  brep_reference_id: topologyReference!.reference_id,
                  brep_design_version: topologySelection!.designVersion,
                  ...(topologySelection!.edgePoint ? {
                    brep_source_key: topologyReference!.source_keys![0],
                    brep_point_role: topologySelection!.edgePoint.point_role,
                    brep_endpoint_source_key: topologySelection!.edgePoint.endpoint_source_key,
                  } : {}) };
          const annotation: DrawingAnnotation = {
            annotation_id: `drawing-${crypto.randomUUID().replaceAll("-", "")}`,
            ...target, kind: annotationKind, value: Number(value),
            symbol: annotationKind === "geometric" ? symbol : null,
            datum_ids: requiresDatum && datumId ? [datumId] : [],
            source_kind: sourceKind, source_reference: sourceReference.trim(),
          };
          if (await state.addDrawingAnnotation(annotation)) setSourceReference("");
        }}>
          <label className="stacked-label">
            标注目标
            <select value={targetMode} onChange={(event) => setTargetMode(event.target.value as typeof targetMode)}>
              <option value="feature_parameter">特征参数</option><option value="sketch_constraint">CNC 草图尺寸约束</option>
              <option value="brep_reference" disabled={!topologySelection}>B-rep 面/边/顶点定位</option>
            </select>
          </label>
          {targetMode === "feature_parameter" ? <>
          <label className="stacked-label">
            特征
            <select value={featureId} onChange={(event) => { setFeatureId(event.target.value); setParameter(""); }}>
              {sources.features.map((item) => <option key={item.feature_id} value={item.feature_id}>{item.name} · {item.feature_id}</option>)}
            </select>
          </label>
          <label className="stacked-label">
            目标参数
            <select value={selectedParameter} onChange={(event) => setParameter(event.target.value)} disabled={!parameters.length}>
              {parameters.map(([name]) => <option key={name} value={name}>{name}</option>)}
            </select>
          </label>
          </> : targetMode === "brep_reference" ? <>
            {topologySelection && topologyReference ? <div className="assumptions">
              <strong>{topologySelection.partName} · {topologySelection.edgePoint ? topologySelection.edgePoint.point_role === "center" ? "派生圆心" : "派生端点" : topologyReference.kind === "face" ? "面" : topologyReference.kind === "edge" ? "边" : "顶点"} · {topologyReference.geometry_type}</strong>
              <p>参考点：{(topologySelection.edgePoint?.point_mm ?? topologyReference.point_mm).map((value) => value.toFixed(3)).join(", ")} mm</p>
              <p>当前修订：v{topologySelection.designVersion} · {topologyReference.reference_id}</p>
              {(!topologyReference.selectable || !derivedValid) && <p className="warning-text">该几何引用不唯一，不能添加位置标注。</p>}
            </div> : <p className="muted small">先关闭对话框，在视口中选中唯一的 B-rep 面、边或顶点。</p>}
          </> : <>
            <label className="stacked-label">
              草图
              <select value={selectedSketch?.sketch_id ?? ""} onChange={(event) => { setSketchId(event.target.value); setConstraintId(""); }}>
                {sketchOptions.map((item) => <option key={item.sketch_id} value={item.sketch_id}>{item.name} · {item.sketch_id}</option>)}
              </select>
            </label>
            <label className="stacked-label">
              草图约束
              <select value={selectedSketchTarget?.constraint.constraint_id ?? ""} onChange={(event) => setConstraintId(event.target.value)}>
                {sketchConstraints.map((item) => <option key={item.constraint.constraint_id} value={item.constraint.constraint_id}>
                  {item.constraint.kind === "angle" ? "夹角" : item.constraint.kind === "orientation" ? "方向角"
                    : item.constraint.kind === "arc_angle" ? "圆弧角" : item.constraint.kind === "diameter" ? "直径" : item.constraint.kind === "radius"
                    ? item.sketch.entities.some((entity) => entity.entity_id === item.constraint.entity_ids[0] && entity.type === "arc")
                      ? "圆弧半径" : "半径"
                    : item.constraint.kind === "distance" ? "定位间距" : "线长"}
                  · {item.constraint.entity_ids.join(" / ")} · {item.constraint.kind === "diameter" && "Ø"}{item.constraint.value}{item.constraint.kind === "angle"
                    || item.constraint.kind === "arc_angle" || item.constraint.kind === "orientation" ? "°" : " mm"}
                </option>)}
              </select>
            </label>
          </>}
          {targetMode !== "sketch_constraint" && <label className="stacked-label">
            标注类型
            <select value={annotationKind} disabled={targetMode === "brep_reference" && (topologyReference?.kind === "vertex" || !!topologySelection?.edgePoint)}
              onChange={(event) => setKind(event.target.value as DrawingAnnotation["kind"])}>
              <option value="linear">线性公差（mm）</option><option value="angular">角度公差（°）</option><option value="geometric">几何公差（mm）</option>
            </select>
          </label>}
          {targetMode !== "sketch_constraint" && annotationKind === "geometric" && <>
            <label className="stacked-label">
              几何特征
              <select value={symbol} onChange={(event) => setSymbol(event.target.value as NonNullable<DrawingAnnotation["symbol"]>)}>
                <option value="flatness">平面度</option><option value="parallelism">平行度</option>
                <option value="perpendicularity">垂直度</option><option value="position">位置度</option>
              </select>
            </label>
            {requiresDatum && <label className="stacked-label">
              参考基准
              <select required value={datumId} onChange={(event) => setDatumId(event.target.value)}>
                <option value="">选择已定义的有效基准</option>
                {datums.map((item) => <option key={item.datum_id} value={item.datum_id}>{item.name} · {item.datum_id}</option>)}
              </select>
            </label>}
          </>}
          <label className="stacked-label">
            公差值（{annotationKind === "angular" ? "°" : "mm"}）
            <input required type="number" min="0.000001" max="1000" step="any" value={value} onChange={(event) => setValue(event.target.value)} />
          </label>
          <label className="stacked-label">
            来源类型
            <select value={sourceKind} onChange={(event) => setSourceKind(event.target.value as DrawingAnnotation["source_kind"])}>
              <option value="user_instruction">用户明确要求</option><option value="standard">标准</option><option value="document">来源文件</option>
            </select>
          </label>
          <label className="stacked-label">
            来源与条款
            <input required maxLength={120} value={sourceReference} onChange={(event) => setSourceReference(event.target.value)} placeholder="例如：用户指定；标准号、版本与条款；文件名与页码" />
          </label>
          <button className="primary" disabled={!!state.busy
            || (targetMode === "feature_parameter" ? !selectedParameter
              : targetMode === "sketch_constraint" ? !selectedSketchTarget
                : !topologySelection || !topologyReference?.selectable || topologySelection.designVersion !== project.current_version || !derivedValid)
            || !sourceReference.trim() || (requiresDatum && (!datumId || !datums.length))}>
            暂存标注
          </button>
        </form>
        {project.drawing_annotations.length > 0 && <ul className="drawing-annotation-list">
          {project.drawing_annotations.map((item) => <li key={item.annotation_id}>
            <span><strong>{item.brep_reference_id ? `B-rep${item.brep_point_role ? item.brep_point_role === "center" ? " 派生圆心" : " 派生端点" : ""} · ${item.brep_part_id} · v${item.brep_design_version}`
              : item.feature_id ? `${item.feature_id}.${item.parameter}` : `${item.sketch_id}.${item.constraint_id}`}</strong><small>{item.topology_origin
                ? `来源项目 ${item.topology_origin.project_id} · 源修订 v${item.topology_origin.design_version} · 位置引用失效 · 需重新选择`
                : item.brep_reference_id && item.brep_design_version !== project.current_version
                ? "旧修订位置引用 · 需重新选择" : item.kind === "geometric" ? `${item.symbol} ${item.value} mm`
                  : `±${item.value}${item.kind === "angular" ? "°" : " mm"}`} · {item.source_reference}</small></span>
            <button className="text-button" disabled={!!state.busy} onClick={() => void state.deleteDrawingAnnotation(item.annotation_id)}>移除</button>
          </li>)}
        </ul>}
        {state.error && <p className="warning-text" role="alert">{state.error}</p>}
      </div>
        <footer><span>标注先暂存；保存版本后写入项目并生成可回退修订。</span><button className="secondary" onClick={onClose}>完成</button></footer>
    </Modal>
  );
}

export default function App() {
  const state = useDesign();
  const { project, busy, selected, hidden } = state;
  const [page, setPage] = useState<ManagementPageName>("workbench");
  const pendingCount = state.pendingChanges.length;
  const hasDraft = state.pendingProjectId !== null;
  const pendingConflict = hasDraft && (state.pendingProjectId !== project?.id
    || state.pendingBaseVersion !== project?.current_version);
  const [view, setView] = useState<ViewOptions>(initialView),
    [inspector, setInspector] = useState<"parameters" | "checks">("parameters"),
    [dock, setDock] = useState<"assistant" | "logs">("assistant"),
    [transformMode, setTransformMode] = useState<"select" | "translate">("select"),
    [topologySelectionMode, setTopologySelectionMode] = useState(false);
  const [selectedTopology, setSelectedTopology] = useState<TopologySelection | null>(null);
  const [featureTopologyPicking, setFeatureTopologyPicking] = useState(false);
  const [checkFilter, setCheckFilter] = useState<"all" | Check["status"]>("all");
  const [dockHeight, setDockHeight] = useState<number | null>(null);
  const editorGridRef = useRef<HTMLElement>(null);
  const dockRef = useRef<HTMLElement>(null);
  const dockDrag = useRef<{ pointerId: number; startY: number; startHeight: number } | null>(null);
  const [dialog, setDialog] = useState<
      "new" | "add" | "sketch" | "step" | "json" | "history" | "feature-order" | "candidates" | "spec" | "brief" | "agent" | "drawing" | "parameters" | null
    >(null),
    [exportOpen, setExportOpen] = useState(false),
    [drawingTolerance, setDrawingTolerance] = useState(""),
    [drawingReceipt, setDrawingReceipt] = useState<{ version: number; toleranceMm?: number; sha256: string } | null>(null),
    [approvedDrawingSha, setApprovedDrawingSha] = useState<string | null>(null),
    [displayOpen, setDisplayOpen] = useState(false),
    [newName, setNewName] = useState("新结构设计"),
    [newTemplate, setNewTemplate] = useState<"blank" | "enclosure">("blank"),
    [newRequest, setNewRequest] = useState(""),
    [message, setMessage] = useState(""),
    [pendingAttachments, setPendingAttachments] = useState<File[]>([]),
    [attachmentError, setAttachmentError] = useState(""),
    [agentMode, setAgentMode] = useState("local");
  const attachmentInput = useRef<HTMLInputElement>(null);
  useEffect(() => { void state.init(); }, []);
  useEffect(() => {
    if (!hasDraft) return;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ""; };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [hasDraft]);
  useEffect(() => {
    setDrawingReceipt(null);
    setApprovedDrawingSha(null);
    setSelectedTopology(null);
  }, [project?.id, project?.current_version]);
  useEffect(() => { setCheckFilter("all"); }, [project?.id]);
  useEffect(() => { setPendingAttachments([]); setAttachmentError(""); }, [project?.id]);
  useEffect(() => {
    const clampDockHeight = () => setDockHeight((height) => {
      if (height === null) return null;
      const { min, max } = dockHeightLimits();
      return Math.round(Math.min(max, Math.max(min, height)));
    });
    window.addEventListener("resize", clampDockHeight);
    return () => window.removeEventListener("resize", clampDockHeight);
  }, []);
  useEffect(() => {
    if (!state.user?.is_admin) return;
    void request("/agent/config")
      .then((r) => {
        const c = configSchema.parse(r);
        setAgentMode(c.mode || "local");
      })
      .catch(() => {});
  }, [state.user?.id]);
  const selectedInstanceId = selected?.startsWith("instance:") ? selected.slice(9) : null;
  const drawingToleranceMm = drawingTolerance.trim() ? Number(drawingTolerance) : undefined;
  const invalidDrawingTolerance = drawingToleranceMm !== undefined
    && (!Number.isFinite(drawingToleranceMm) || drawingToleranceMm <= 0 || drawingToleranceMm > 100);
  const drawingReceiptMatches = !!project && drawingReceipt?.version === project.current_version
    && drawingReceipt.toleranceMm === drawingToleranceMm;
  const feature = selectedInstanceId ? undefined : project?.features.find((f) => f.feature_id === selected);
  const selectedInstance = selectedInstanceId ? project?.instances.find((instance) => instance.instance_id === selectedInstanceId) : undefined;
  const selectedDefinition = selectedInstance && project?.part_definitions.find((part) => part.definition_id === selectedInstance.definition_id);
  const failCount =
      project?.checks.filter((c) => c.status === "fail").length ?? 0,
    passCount = project?.checks.filter((c) => c.status === "pass").length ?? 0,
    unchecked =
      project?.checks.filter((c) => c.status === "not_checked").length ?? 0;
  const windowWidth = typeof window === "undefined" ? 1280 : window.innerWidth;
  const defaultDockHeight = windowWidth >= 1600 ? 215 : windowWidth <= 760 ? 195 : windowWidth <= 960 ? 185 : 197;
  const currentDockHeight = dockHeight ?? defaultDockHeight;
  const dockLimits = dockHeightLimits();
  const visibleChecks = (project?.checks ?? []).filter((check) => checkFilter === "all" || check.status === checkFilter);
  const checkFilterLabel = checkFilter === "pass" ? "通过"
    : checkFilter === "fail" ? "需修改"
      : checkFilter === "not_checked" ? "未验证" : "";
  const weight = project?.geometry && project.spec.material.density_g_cm3 !== null
    ? (project.geometry.exact.volume_mm3 / 1000) *
      project.spec.material.density_g_cm3
    : null;
  function toggle(
    key: "grid" | "axes" | "clip" | "explode" | "bbox" | "dimensions",
  ) {
    setView((v) => ({ ...v, [key]: !v[key] }));
  }
  function dockHeightLimits() {
    const min = 140;
    const width = typeof window === "undefined" ? 1280 : window.innerWidth;
    const mobile = width <= 760;
    const windowHeight = typeof window === "undefined" ? 800 : window.innerHeight;
    const availableHeight = editorGridRef.current?.clientHeight || Math.max(0, windowHeight - 150);
    const max = mobile
      ? Math.min(520, Math.max(min, windowHeight * 0.65))
      : Math.min(560, Math.max(min, availableHeight
        - (width >= 1600 ? 300 : 250)));
    return { min, max: Math.max(min, max) };
  }
  function resizeDock(height: number) {
    const { min, max } = dockHeightLimits();
    setDockHeight(Math.round(Math.min(max, Math.max(min, height))));
  }
  function startDockResize(event: ReactPointerEvent<HTMLDivElement>) {
    if (event.pointerType === "mouse" && event.button !== 0) return;
    event.preventDefault();
    dockDrag.current = {
      pointerId: event.pointerId,
      startY: event.clientY,
      startHeight: dockRef.current?.getBoundingClientRect().height ?? dockHeight ?? 197,
    };
    event.currentTarget.setPointerCapture(event.pointerId);
  }
  function moveDockResize(event: ReactPointerEvent<HTMLDivElement>) {
    const drag = dockDrag.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    resizeDock(drag.startHeight + drag.startY - event.clientY);
  }
  function endDockResize() {
    dockDrag.current = null;
  }
  function keyDockResize(event: ReactKeyboardEvent<HTMLDivElement>) {
    const current = dockHeight ?? dockRef.current?.getBoundingClientRect().height ?? 197;
    if (event.key === "ArrowUp") resizeDock(current + 16);
    else if (event.key === "ArrowDown") resizeDock(current - 16);
    else if (event.key === "Home") resizeDock(dockHeightLimits().min);
    else if (event.key === "End") resizeDock(dockHeightLimits().max);
    else return;
    event.preventDefault();
  }
  async function send(e: FormEvent) {
    e.preventDefault();
    if (!message.trim() && !pendingAttachments.length) return;
    const value = message.trim() || "请读取附件中的配件参数，并结合当前设计进行建模；有关键参数不明确时先向我确认。";
    const files = pendingAttachments;
    if (await state.agent(value, !!project?.ai_paused, files)) {
      setMessage("");
      setPendingAttachments([]);
      setAttachmentError("");
    }
  }
  function addAttachments(selected: FileList | null) {
    if (!selected?.length) return;
    const incoming = Array.from(selected);
    const next = [...pendingAttachments, ...incoming];
    const accepted = /\.(png|jpe?g|webp|gif|pdf|docx|pptx|xlsx|csv|json|xml|ya?ml|txt|md|html?)$/i;
    if (next.length > 5) setAttachmentError("一次最多添加 5 个文件。");
    else if (incoming.some((file) => !accepted.test(file.name))) setAttachmentError("支持图片、PDF、Word、PowerPoint、Excel、CSV、JSON、XML、YAML、TXT、Markdown 和 HTML。");
    else if (next.some((file) => !file.size || file.size > 10 * 1024 * 1024)
      || next.reduce((sum, file) => sum + file.size, 0) > 20 * 1024 * 1024)
      setAttachmentError("每个文件最大 10 MiB，全部附件合计最大 20 MiB。");
    else {
      setPendingAttachments(next);
      setAttachmentError("");
    }
    if (attachmentInput.current) attachmentInput.current.value = "";
  }
  function removeAttachment(index: number) {
    setPendingAttachments((current) => current.filter((_, item) => item !== index));
    setAttachmentError("");
  }
  const currentRole = state.projects.find((item) => item.id === project?.id)?.role;
  const canEditProject = !!state.user?.is_admin || currentRole === "owner" || currentRole === "editor";
  const activeTaskHere = !!state.activeTaskId && state.activeTaskProjectId === project?.id;
  const draftActionsDisabled = !!busy || pendingConflict || !canEditProject
    || (activeTaskHere && ["queued", "running"].includes(state.taskStatus ?? ""));
  const taskStatusLabel = state.taskStatus === "queued" ? "排队中"
    : state.taskStatus === "running" ? "执行中"
      : state.taskStatus === "paused" ? "已暂停" : "";
  const taskStageLabel = state.taskStage?.startsWith("tool:")
    ? `调用 ${state.taskStage.slice(5)}`
    : state.taskStage === "waiting_for_model" ? "等待模型回复"
      : state.taskStage === "planning" ? "整理任务"
        : "";
  const drawInstance = (instanceId: string, depth: number): ReactNode => {
    const instance = project?.instances.find((item) => item.instance_id === instanceId);
    if (!instance || !project) return null;
    const definition = project.part_definitions.find((item) => item.definition_id === instance.definition_id);
    const children = project.instances.filter((item) => item.parent_instance_id === instance.instance_id);
    return <div key={instance.instance_id}>
      <div className={`feature-row ${selectedInstanceId === instance.instance_id ? "selected" : ""} ${hidden.includes(instance.instance_id) ? "hidden-feature" : ""}`}
        style={{ paddingLeft: 12 + depth * 14 }}>
        <button className="feature-select" onClick={() => { state.select(`instance:${instance.instance_id}`); setInspector("parameters"); }}>
          <span className={`feature-icon ${definition?.kind === "purchased" ? "purchased" : ""}`}>
            {children.length ? <Boxes size={14} /> : <Box size={14} />}
          </span>
          <span>{instance.name}</span>
          {definition?.kind === "purchased" && <em>STEP</em>}
        </button>
        <button className="visibility" title={hidden.includes(instance.instance_id) ? "显示零件" : "隐藏零件"}
          aria-label={`${hidden.includes(instance.instance_id) ? "显示" : "隐藏"}${instance.name}`}
          onClick={() => state.toggleHidden(instance.instance_id)}>
          {hidden.includes(instance.instance_id) ? <EyeOff size={13} /> : <Eye size={13} />}
        </button>
      </div>
      {children.map((child) => drawInstance(child.instance_id, depth + 1))}
    </div>;
  };
  if (!state.authReady)
    return <main className="auth-gate"><LoaderCircle className="spin" /><span>连接设计服务…</span></main>;
  if (!state.user)
    return <AuthGate setupRequired={state.setupRequired} connected={state.connected} busy={!!busy}
      error={state.error} onSubmit={state.authenticate} />;
  if (page === "projects") return <ProjectManagementPage onPage={setPage} onOpenProject={async (id) => {
    await state.load(id);
    if (useDesign.getState().project?.id === id) setPage("workbench");
  }} />;
  if (page === "users" && state.user.is_admin) return <UserManagementPage onPage={setPage} />;
  return (
    <div className="app-shell">
      <header className="app-header">
        <a className="brand" href="/" aria-label="构形设计工作台">
          <span className="brand-mark">
            <Box size={25} strokeWidth={1.6} />
          </span>
          <strong>
            构形<span>FORM / ENGINEERING</span>
          </strong>
        </a>
        <div className="project-switcher">
          <FolderOpen size={15} />
          <select
            aria-label="切换项目"
            value={project?.id || ""}
            disabled={!!busy || !state.projects.length}
            onChange={(e) => void state.load(e.target.value)}
          >
            {!project && <option value="">选择设计项目</option>}
            {state.projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
          <ChevronDown size={12} />
          {project && (
            <span className="version-chip">v{project.current_version}</span>
          )}
        </div>
        <div className="header-actions">
          <span className="save-state">
            <span className={busy || hasDraft ? "status-dot idle" : "status-dot"} />
            {busy
              ? "计算中"
              : hasDraft
                ? pendingConflict ? "草稿基准已变化" : pendingCount ? `${pendingCount} 项待保存` : "草稿已撤销 · 可重做"
              : project
                ? currentRole === "viewer" && !state.user.is_admin ? "只读查看" : `已保存 v${project.current_version}`
                : state.connected
                  ? "服务已连接"
                  : "服务离线"}
          </span>
          {pendingCount > 0 &&
            <button className="header-button save-version" aria-label={`保存${pendingCount}项修改为新版本`}
              title={pendingConflict ? "项目版本已变化，请放弃草稿并重新加载" : `保存${pendingCount}项修改为一个新版本`}
              disabled={draftActionsDisabled}
              onClick={() => void state.savePendingChanges()}>
              <Save size={15} /><span>保存版本</span>
            </button>}
          {hasDraft &&
            <button className="header-button discard-version" aria-label="放弃未保存修改"
              title="放弃已暂存草稿及其撤销历史，并删除本机草稿"
              disabled={!!busy}
              onClick={() => window.confirm("放弃已暂存草稿及其撤销历史，并删除本机草稿？") && void state.discardPendingChanges()}>
              <X size={15} /><span>放弃</span>
            </button>}
          <button
            aria-label="新建项目"
            title="新建项目"
            className="header-button"
            disabled={!!busy || !state.connected}
            onClick={() => { setNewTemplate("blank"); setNewRequest(""); setDialog("new"); }}
          >
            <Plus size={15} />
            新建项目
          </button>
          <button className="header-button" disabled={!!busy || !state.connected || (currentRole === "viewer" && !state.user.is_admin)}
            onClick={() => setDialog("step")}>
            <Upload size={14} />导入 STEP
          </button>
          <button className="header-button" disabled={!!busy || !state.connected}
            onClick={() => setDialog("json")}>
            <FileJson size={14} />导入 JSON
          </button>
          <button className="header-button" disabled={!!busy} onClick={() => setPage("projects")}><FolderOpen size={14} />项目管理</button>
          {state.user.is_admin && <button className="header-button" disabled={!!busy} onClick={() => setPage("users")}><Users size={14} />用户管理</button>}
          <a className="header-button manual-link" href="/manual.html" target="_blank" rel="noreferrer" aria-label="使用手册" title="使用手册"><FileText size={14} /><span>使用手册</span></a>
          <span className="user-chip">{state.user.username}</span>
          <button className="icon-button" title="退出登录" aria-label="退出登录" disabled={!!busy} onClick={() => void state.logout()}>
            <LogOut size={15} />
          </button>
          <div className="menu-anchor">
            <button
              aria-label="导出设计文件"
              title="导出设计文件"
              className="header-export"
            disabled={!project || !!busy || pendingCount > 0}
              onClick={() => setExportOpen(!exportOpen)}
            >
              <Download size={14} />
              导出
              <ChevronDown size={12} />
            </button>
            {exportOpen && (
              <div className="popover export-menu">
                <label className="export-tolerance">
                  PDF 一般公差（mm，可留空）
                  <input aria-label="PDF 一般公差（mm）" type="number" min="0.001" max="100" step="0.01"
                    value={drawingTolerance} onChange={(event) => setDrawingTolerance(event.target.value)} />
                </label>
                <button onClick={() => { setExportOpen(false); setDialog("drawing"); }}>
                  <FileText size={14} /><span>图纸公差与 GD&T</span>
                </button>
                {[
                  ["step", "STEP 精确实体"],
                  ["stl", "STL 三角网格"],
                  ...(project?.geometry ? [["pdf", "工程图 PDF"]] : []),
                  ["json", "完整项目 JSON"],
                  ["bom", "BOM 零件清单"],
                  ...(project?.geometry?.flat_pattern?.status === "available" ? [["dxf", "钣金展开 DXF"]] : []),
                ].map(([format, label]) => (
                  <button
                    key={format}
                    disabled={format === "pdf" && invalidDrawingTolerance}
                    onClick={() => {
                      setExportOpen(false);
                      void state.export(format, format === "pdf" ? drawingToleranceMm : undefined).then((sha256) => {
                        if (format === "pdf" && sha256 && project) {
                          setDrawingReceipt({ version: project.current_version, toleranceMm: drawingToleranceMm, sha256 });
                          setApprovedDrawingSha((current) => current === sha256 ? current : null);
                        }
                      });
                    }}
                  >
                    {format === "json" ? (
                      <FileJson size={14} />
                    ) : (
                      <Download size={14} />
                    )}
                    <span>{label}</span>
                  </button>
                ))}
                {drawingReceiptMatches && drawingReceipt && <button
                  disabled={!!busy}
                  onClick={() => void state.approveDrawing(drawingReceipt.sha256, drawingReceipt.toleranceMm)
                    .then((saved) => { if (saved) setApprovedDrawingSha(drawingReceipt.sha256); })}
                >
                  <ShieldCheck size={14} />
                  <span>{approvedDrawingSha === drawingReceipt.sha256 ? "已批准；再次导出可查看记录" : "批准此图纸用于设计评审"}</span>
                </button>}
                <p>制造零件导出不含器件包络</p>
              </div>
            )}
          </div>
        </div>
      </header>
      <nav className="workspace-toolbar" aria-label="设计工具">
        <div className="workbench-label">
          <Layers3 size={15} />
          <strong>结构设计</strong>
          <span>WORKBENCH</span>
        </div>
        <div className="tool-group">
          <button disabled={!project || !!busy} onClick={() => setDialog("brief")} aria-label="项目需求与澄清">
            <FileText size={14} />
            需求{project?.design_brief?.clarification_questions.length ? ` · ${project.design_brief.clarification_questions.length}` : ""}
          </button>
          <button disabled={!state.connected || !!busy || (currentRole === "viewer" && !state.user.is_admin)} onClick={() => setDialog("step")}>
            <Upload size={14} />
            导入 STEP
          </button>
          <button disabled={!state.connected || !!busy} onClick={() => setDialog("json")}>
            <FileJson size={14} />
            导入 JSON
          </button>
          <button
            disabled={!project || !!busy}
            onClick={() => setDialog("add")}
          >
            <Plus size={15} />
            添加特征
          </button>
          <button disabled={!project || !!busy || !canEditProject} onClick={() => { setTopologySelectionMode(false); setDialog("sketch"); }}>
            <Ruler size={14} />草图{project?.sketches.length ? ` · ${project.sketches.length}` : ""}
          </button>
          <button disabled={!project || !!busy} onClick={() => setDialog("parameters")}>
            <SlidersHorizontal size={14} />命名参数
          </button>
          <button
            disabled={!project || !!busy}
            onClick={() =>
              void state.tool("recompute_model", {}, "重算精确模型")
            }
          >
            <RotateCcw size={14} />
            重算
          </button>
          <i />
          <button
            disabled={!project || !!busy || pendingCount > 0}
            onClick={() => {
              setInspector("checks");
              void state.tool("run_manufacturing_checks", {}, "执行结构检查");
            }}
          >
            <ShieldCheck size={15} />
            结构检查
            {failCount > 0 && <span className="count-badge">{failCount}</span>}
          </button>
          <button
            disabled={!project || !!busy}
            onClick={() => setDialog("candidates")}
          >
            <GitBranch size={15} />
            方案探索
          </button>
        </div>
        <div className="toolbar-end">
          <button
            className="icon-button"
            title="撤销（恢复为新版本）"
            aria-label="撤销"
            disabled={!state.undoStack.length || !!busy}
            onClick={() => void state.undo()}
          >
            <Undo2 size={15} />
          </button>
          <button
            className="icon-button"
            title="重做（恢复为新版本）"
            aria-label="重做"
            disabled={!state.redoStack.length || !!busy}
            onClick={() => void state.redo()}
          >
            <Redo2 size={15} />
          </button>
          <button
            aria-label="版本历史"
            title="版本历史"
            disabled={!project || !!busy}
            onClick={() => setDialog("history")}
          >
            <History size={15} />
            <span>版本历史</span>
          </button>
          <button
            className="icon-button"
            title="设计约束与材料"
            aria-label="设计约束与材料"
            disabled={!project}
            onClick={() => setDialog("spec")}
          >
            <Settings2 size={16} />
          </button>
        </div>
      </nav>
      {(hasDraft || state.draftNotice) && <div className="draft-banner" role="status" aria-live="polite">
        <span>{state.draftNotice ?? `已暂存草稿：${pendingCount} 项待保存修改 · 基于 v${state.pendingBaseVersion}`}</span>
        {hasDraft && <span className="draft-scope">草稿历史只记录已暂存命令；弹窗内尚未暂存的编辑不在此历史中。</span>}
        {hasDraft && <div className="draft-actions">
          <button aria-label="撤销已暂存草稿" title="撤销上一次暂存命令；一次批量暂存整体撤销"
            disabled={draftActionsDisabled || !state.draftUndoStack.length} onClick={state.undoDraft}>
            <Undo2 size={14} /><span>撤销草稿</span>
          </button>
          <button aria-label="重做已暂存草稿" title="重做上一次撤销的暂存命令"
            disabled={draftActionsDisabled || !state.draftRedoStack.length} onClick={state.redoDraft}>
            <Redo2 size={14} /><span>重做草稿</span>
          </button>
        </div>}
      </div>}
      {state.draftPersistenceError && <div className="draft-banner draft-warning" role="alert">
        <TriangleAlert size={16} /><span>{state.draftPersistenceError}</span>
      </div>}
      {state.error && (
        <div className="error-banner" role="alert">
          <TriangleAlert size={16} />
          <span>{state.error}</span>
          <button
            onClick={() =>
              project ? void state.load(project.id) : void state.init()
            }
          >
            重新加载
          </button>
          <button aria-label="关闭错误" onClick={state.dismiss}>
            <X size={15} />
          </button>
        </div>
      )}
      <main
        ref={editorGridRef}
        className="editor-grid"
        style={dockHeight === null ? undefined : { "--dock-height": `${dockHeight}px` } as CSSProperties}
      >
        <aside className="structure-panel">
          <div className="panel-title">
            <span>项目结构</span>
            <span className="mono">
              {project?.features.length ?? 0} FEATURES
            </span>
          </div>
          <div className="tree-root">
            <ChevronDown size={13} />
            <Boxes size={16} />
            <strong>{project?.name || "尚未创建项目"}</strong>
            <span className="mono">{project?.instances.length ?? 0}</span>
          </div>
          <div className="feature-tree">
            {project?.instances.filter((instance) => instance.parent_instance_id === null)
              .map((instance) => drawInstance(instance.instance_id, 0))}
            {!!project?.features.length && <div className="tree-section-label">参数化特征
              <button type="button" className="text-button" disabled={draftActionsDisabled || project.features.length < 1}
                onClick={() => setDialog("feature-order")}>特征顺序</button>
            </div>}
            {project && stagedFeatureOrder(project.features, state.pendingChanges).map((f, index, ordered) => {
              const suppressed = stagedFeatureSuppression(f, state.pendingChanges);
              const rollback = stagedRollbackPosition(project, state.pendingChanges);
              const rollbackIndex = rollback === null ? ordered.length : ordered.findIndex((feature) => feature.feature_id === rollback);
              const dormant = index >= rollbackIndex;
              return (
              <Fragment key={f.feature_id}>
              {f.feature_id === rollback && <div className="tree-section-label" role="separator" aria-label="回滚位置">回滚位置</div>}
              <div
                className={`feature-row ${selected === f.feature_id ? "selected" : ""} ${hidden.includes(f.feature_id) || dormant ? "hidden-feature" : ""} ${f.type === "shell" ? "root-feature" : ""}`}
              >
                <button
                  className="feature-select"
                  aria-pressed={selected === f.feature_id}
                  onClick={() => {
                    state.select(f.feature_id);
                    setInspector("parameters");
                  }}
                >
                  <span className={`feature-icon ${f.type}`}>
                    <Box size={14} />
                  </span>
                  <span>{f.name}</span>
                  {dormant && !suppressed && <em>未参与</em>}
                  {f.type === "component" && <em>包络</em>}
                  {(suppressed || suppressed !== f.suppressed) && <em>
                    {suppressed !== f.suppressed ? suppressed ? "待抑制" : "待恢复" : "已抑制"}</em>}
                </button>
                {["shell", "lid", "component"].includes(f.type) && (
                  <button
                    className="visibility"
                    title={
                      hidden.includes(f.feature_id)
                        ? "显示特征"
                        : "隐藏关联零件"
                    }
                    aria-label={`${hidden.includes(f.feature_id) ? "显示" : "隐藏"}${f.name}`}
                    onClick={() => state.toggleHidden(f.feature_id)}
                  >
                    {hidden.includes(f.feature_id) ? (
                      <EyeOff size={13} />
                    ) : (
                      <Eye size={13} />
                    )}
                  </button>
                )}
              </div>
              </Fragment>
            ); })}
          </div>
          {project && (
            <button
              className="add-feature-link"
              disabled={!!busy}
              onClick={() => setDialog("add")}
            >
              <Plus size={13} />
              添加特征
            </button>
          )}
          <div className="structure-bottom">
            <button
              className="constraint-button"
              disabled={!project}
              onClick={() => setDialog("spec")}
            >
              <SlidersHorizontal size={15} />
              <span>
                设计约束
                <small>
                  {project
                    ? `${project.spec.max_dimensions.length} × ${project.spec.max_dimensions.width} × ${project.spec.max_dimensions.height} mm`
                    : "最大尺寸 · 材料 · 间隙"}
                </small>
              </span>
              <ChevronRight size={13} />
            </button>
            <div className="material-summary">
              <span className="material-swatch" />
              <div>
                <strong>{project?.spec.material.name || "ABS"}</strong>
              </div>
            </div>
            <div className="project-measures">
              <div>
                <span>材料体积</span>
                <strong>
                  {project?.geometry
                    ? (project.geometry.exact.volume_mm3 / 1000).toFixed(1)
                    : "—"}
                  <small>cm³</small>
                </strong>
              </div>
              <div>
                <span>估算质量</span>
                <strong>
                  {weight === null ? "—" : weight.toFixed(1)}
                  <small>g</small>
                </strong>
              </div>
            </div>
            <p className="scope-note">
              工程预览
              <br />
              尚未完成制造验证
            </p>
          </div>
        </aside>
        <section className="viewport-panel">
          <div className="view-toolbar">
            <div className="segmented">
              {(
                [
                  ["iso", "等轴"],
                  ["top", "顶"],
                  ["front", "前"],
                  ["right", "右"],
                ] as const
              ).map(([key, label]) => (
                <button
                  key={key}
                  className={view.preset === key ? "active" : ""}
                  onClick={() =>
                    setView((v) => ({ ...v, preset: key, reset: v.reset + 1 }))
                  }
                >
                  {label}
                </button>
              ))}
            </div>
            <div className="view-tools">
              <button aria-label="切换零件拖动" title="选择零件后拖动预览平移"
                disabled={!selectedInstance || !!busy || (currentRole === "viewer" && !state.user.is_admin)}
                className={transformMode === "translate" ? "active" : ""}
                onClick={() => {
                  setTopologySelectionMode(false);
                  setTransformMode((mode) => mode === "translate" ? "select" : "translate");
                }}>
                <Move3D size={15} /><span>拖动定位</span>
              </button>
              <button aria-label="切换 B-rep 面边顶点定位" title="选择当前设计修订中的精确 B-rep 面、边或顶点"
                aria-pressed={topologySelectionMode}
                disabled={!project?.geometry?.parts.some((part) => part.topology_refs.length > 0)}
                className={topologySelectionMode ? "active" : ""}
                onClick={() => {
                  setTopologySelectionMode((mode) => !mode);
                  setTransformMode("select");
                }}>
                <span>面/边/顶点定位</span>
              </button>
              <button aria-label="标注选中的 B-rep 面、边或顶点" title="将已选中的当前修订 B-rep 面、边或顶点用于图纸位置标注"
                disabled={!selectedTopology?.reference.selectable || selectedTopology.designVersion !== project?.current_version
                  || !canEditProject || pendingCount > 0
                  || !!selectedTopology?.edgePoint && (!project || !derivedPointInDefinition(project, selectedTopology))}
                onClick={() => { setTopologySelectionMode(false); setDialog("drawing"); }}>
                <span>位置标注</span>
              </button>
              <button aria-label={selectedTopology?.edgePoint ? "从选中派生点创建点基准" : "从选中顶点创建点基准"} disabled={!project || !selectedTopology
                || !(selectedTopology.edgePoint ? derivedPointInDefinition(project, selectedTopology)
                  : vertexPointInDefinition(project, selectedTopology)) || !canEditProject || pendingCount > 0}
                onClick={() => {
                  if (!selectedTopology) return;
                  state.select(`instance:${selectedTopology.partId}`); setInspector("parameters");
                }}><span>点基准</span></button>
              <button
                aria-label="切换剖切视图"
                className={view.clip ? "active" : ""}
                title="剖切视图（封口基于显示网格，仅辅助查看；不修改精确实体或导出）"
                onClick={() => toggle("clip")}
              >
                <ScanLine size={15} />
                <span>剖切</span>
              </button>
              <button
                aria-label="切换爆炸视图"
                title="切换爆炸视图"
                className={view.explode ? "active" : ""}
                onClick={() => toggle("explode")}
              >
                <Layers3 size={15} />
                <span>爆炸</span>
              </button>
              <i />
              <button
                aria-label="切换正交或透视投影"
                title="切换投影"
                onClick={() =>
                  setView((v) => ({
                    ...v,
                    projection:
                      v.projection === "orthographic"
                        ? "perspective"
                        : "orthographic",
                  }))
                }
              >
                <Box size={14} />
                <span>
                  {view.projection === "orthographic" ? "正交" : "透视"}
                </span>
              </button>
              <button
                className="icon-button"
                title="适配视图"
                aria-label="适配视图"
                onClick={() => setView((v) => ({ ...v, reset: v.reset + 1 }))}
              >
                <Maximize size={15} />
              </button>
              <div className="menu-anchor">
                <button
                  className={`icon-button ${displayOpen ? "active" : ""}`}
                  aria-label="显示设置"
                  title="显示设置"
                  onClick={() => setDisplayOpen(!displayOpen)}
                >
                  <SlidersHorizontal size={15} />
                </button>
                {displayOpen && (
                  <div className="popover display-menu">
                    <strong>视口显示</strong>
                    {(
                      [
                        ["grid", "网格"],
                        ["axes", "坐标轴"],
                        ["bbox", "包围盒"],
                        ["dimensions", "总尺寸"],
                      ] as const
                    ).map(([key, label]) => (
                      <label key={key}>
                        <span>{label}</span>
                        <input
                          type="checkbox"
                          checked={view[key]}
                          onChange={() => toggle(key)}
                        />
                      </label>
                    ))}
                    <label className="opacity-label">
                      <span>实体不透明度</span>
                      <input
                        type="range"
                        min={0.15}
                        max={1}
                        step={0.05}
                        value={view.opacity}
                        onChange={(e) =>
                          setView((v) => ({
                            ...v,
                            opacity: Number(e.target.value),
                          }))
                        }
                      />
                    </label>
                  </div>
                )}
              </div>
            </div>
          </div>
          <div className="viewport-lazy-frame">
            <Suspense fallback={<div className="viewport-lazy-fallback" role="status">加载三维视图…</div>}>
              <Viewport view={view} transformMode={transformMode} topologySelectionMode={topologySelectionMode}
                onTopologySelect={(selection) => {
                  setSelectedTopology(selection);
                  if (featureTopologyPicking && selection) {
                    setFeatureTopologyPicking(false);
                    setTopologySelectionMode(false);
                    setDialog("add");
                  }
                }} />
            </Suspense>
          </div>
        </section>
        <aside className="inspector-panel">
          <div className="panel-tabs">
            <button
              className={inspector === "parameters" ? "active" : ""}
              onClick={() => setInspector("parameters")}
            >
              特征参数
            </button>
            <button
              className={inspector === "checks" ? "active" : ""}
              onClick={() => setInspector("checks")}
            >
              检查报告{failCount > 0 && <span>{failCount}</span>}
            </button>
          </div>
          <div className="inspector-content">
            {inspector === "parameters" ? (
              feature ? (
                <FeatureEditor feature={feature} disabled={draftActionsDisabled} />
              ) : selectedInstance && selectedDefinition ? (
                <PartInstanceEditor key={selectedInstance.instance_id} instance={selectedInstance} definition={selectedDefinition}
                  topologySelection={selectedTopology} />
              ) : (
                <div className="inspector-empty">
                  <SlidersHorizontal size={24} />
                  <p>选择结构</p>
                </div>
              )
            ) : (
              <>
                <div className="checks-summary" role="group" aria-label="筛选检查报告状态">
                  <button
                    type="button"
                    className={checkFilter === "pass" ? "active" : ""}
                    aria-label={`只显示通过的检查，${passCount} 项`}
                    aria-pressed={checkFilter === "pass"}
                    disabled={passCount === 0}
                    onClick={() => setCheckFilter((current) => current === "pass" ? "all" : "pass")}
                  >
                    <CircleCheck size={15} />
                    <strong>{passCount}</strong>
                    <span>通过</span>
                  </button>
                  <button
                    type="button"
                    className={checkFilter === "fail" ? "active" : ""}
                    aria-label={`只显示需修改的检查，${failCount} 项`}
                    aria-pressed={checkFilter === "fail"}
                    disabled={failCount === 0}
                    onClick={() => setCheckFilter((current) => current === "fail" ? "all" : "fail")}
                  >
                    <TriangleAlert size={15} />
                    <strong>{failCount}</strong>
                    <span>需修改</span>
                  </button>
                  <button
                    type="button"
                    className={checkFilter === "not_checked" ? "active" : ""}
                    aria-label={`只显示未验证的检查，${unchecked} 项`}
                    aria-pressed={checkFilter === "not_checked"}
                    disabled={unchecked === 0}
                    onClick={() => setCheckFilter((current) => current === "not_checked" ? "all" : "not_checked")}
                  >
                    <CircleHelp size={15} />
                    <strong>{unchecked}</strong>
                    <span>未验证</span>
                  </button>
                </div>
                <p className="check-version">
                  <span>当前设计 v{project?.current_version ?? "—"} · 几何与经验性 DFM{checkFilterLabel && ` · 仅显示${checkFilterLabel}`}</span>
                  {checkFilter !== "all" && <button type="button" className="check-filter-reset"
                    onClick={() => setCheckFilter("all")}>显示全部</button>}
                </p>
                {failCount > 0 && <button
                  type="button"
                  className="checks-repair-button"
                  disabled={!canEditProject || !!busy || !!state.activeTaskId}
                  title={!canEditProject ? "当前项目角色只有查看权限" : "让 AI 根据当前失败检查尝试修复并重新检查"}
                  onClick={() => void state.agent(
                    `请基于当前设计 v${project?.current_version}，修复检查报告中所有“需修改”的问题（当前 ${failCount} 项）。只修改与这些失败直接相关的内容，保留已确认需求和锁定参数；不得放宽检查规则或伪造通过结果。使用现有设计工具修改，每次提交后依据同版检查结果继续修复，最多尝试 3 次；如果缺少必要尺寸、来源或约束，先停止并说明需要确认什么。结束时列出已修复和仍未通过的检查。`,
                    !!project?.ai_paused,
                  )}
                >
                  <Sparkles size={13} />
                  AI 修复需修改项
                  <span>{failCount}</span>
                </button>}
                <CheckList checks={visibleChecks} />
                <p className="scope-note">
                  通过基础检查不代表可以生产。
                  <br />
                  专业注塑评估与物理仿真尚未执行。
                </p>
              </>
            )}
          </div>
        </aside>
        <section id="assistant-dock" className="bottom-dock" ref={dockRef}>
          <div
            className="dock-resize-handle"
            role="separator"
            aria-label="调整聊天区高度"
            aria-controls="assistant-dock"
            aria-orientation="horizontal"
            aria-valuemin={dockLimits.min}
            aria-valuemax={dockLimits.max}
            aria-valuenow={currentDockHeight}
            aria-valuestep={16}
            aria-valuetext={`${currentDockHeight} px`}
            tabIndex={0}
            title="拖动调整聊天区高度，也可使用上下方向键"
            onPointerDown={startDockResize}
            onPointerMove={moveDockResize}
            onPointerUp={endDockResize}
            onPointerCancel={endDockResize}
            onKeyDown={keyDockResize}
          >
            <span aria-hidden="true" />
          </div>
          <div className="dock-header">
            <div>
              <button
                className={dock === "assistant" ? "active" : ""}
                onClick={() => setDock("assistant")}
              >
                <Sparkles size={13} />
                设计助手
              </button>
              <button
                className={dock === "logs" ? "active" : ""}
                onClick={() => setDock("logs")}
              >
                <Terminal size={13} />
                操作日志<span>{state.logs.length}</span>
              </button>
            </div>
            {dock === "assistant" && state.user.is_admin ? (
              <button className="agent-mode" onClick={() => setDialog("agent")}>
                {agentMode === "local"
                  ? "本地命令解析 · 非大模型"
                  : "远程工具调用模型"}
                <Settings2 size={12} />
              </button>
            ) : dock === "logs" ? null : (
              <span className="dock-meta">AI 设置由管理员管理</span>
            )}
          </div>
          {dock === "assistant" ? (
            <div className="assistant-body">
              <div className="conversation" aria-live="polite">
                {state.chat.map((c, i) => (
                  <div className={`chat-line ${c.role}`} key={i}>
                    <span>{c.role === "user" ? "你" : "构形"}</span>
                    <p>{c.text}</p>
                  </div>
                ))}
              </div>
              {activeTaskHere && (
                <div className="task-banner" role="status" aria-live="polite">
                  <span>
                    设计任务{taskStatusLabel ? ` · ${taskStatusLabel}` : ""}
                    {taskStageLabel && taskStageLabel !== taskStatusLabel ? ` · ${taskStageLabel}` : ""}
                    {state.taskPauseRequested ? " · 等待安全暂停点" : ""}
                    {state.taskCancelRequested ? " · 等待当前计算结束" : ""}
                  </span>
                  {(state.taskStatus === "queued" || state.taskStatus === "running") && (
                    <>
                      <button type="button" className="text-button" disabled={state.taskPauseRequested || state.taskCancelRequested} onClick={() => void state.pauseAgent()}>
                        暂停任务
                      </button>
                      <button type="button" className="text-button" disabled={state.taskCancelRequested} onClick={() => void state.cancelAgent()}>
                        取消任务
                      </button>
                    </>
                  )}
                  {state.taskStatus === "paused" && (
                    <>
                      <button type="button" className="text-button" disabled={!!busy} onClick={() => void state.resumeAgent()}>
                        从当前版本继续
                      </button>
                      <button type="button" className="text-button" onClick={() => void state.cancelAgent()}>
                        结束任务
                      </button>
                    </>
                  )}
                </div>
              )}
              {project?.ai_paused && !activeTaskHere && (
              <div className="handover-banner" role="status">
                  人工接管中，AI 已暂停。{activeTaskHere ? "当前任务可从最新版本继续。" : "发送新指令或点击继续，将从当前最新版本恢复。"}
                  <button type="button" className="text-button" disabled={!!busy}
                    onClick={() => activeTaskHere && state.taskStatus === "paused"
                      ? void state.resumeAgent()
                      : void state.agent("请从当前最新版本继续设计。", true)}>
                    从当前版本继续
                  </button>
                </div>
              )}
              {pendingAttachments.length > 0 && <div className="chat-attachments" aria-label="待发送附件">
                {pendingAttachments.map((file, index) => (
                  <span className="chat-attachment-chip" key={`${file.name}-${index}`} title={`${file.name} · ${(file.size / 1024).toFixed(0)} KB`}>
                    <FileText size={12} />
                    <span>{file.name}</span>
                    <button type="button" aria-label={`移除附件 ${file.name}`} onClick={() => removeAttachment(index)}>
                      <X size={12} />
                    </button>
                  </span>
                ))}
              </div>}
              {attachmentError && <small className="chat-attachment-error" role="alert">{attachmentError}</small>}
              {pendingAttachments.length > 0 && <small className="chat-attachment-note">附件会解析后发送到当前配置的模型端点；扫描版 PDF 暂不支持 OCR。</small>}
              <form className="chat-input" onSubmit={send}>
                <MessageSquare size={15} />
                <input
                  ref={attachmentInput}
                  className="chat-file-input"
                  type="file"
                  multiple
                  accept=".png,.jpg,.jpeg,.webp,.gif,.pdf,.docx,.pptx,.xlsx,.csv,.json,.xml,.yaml,.yml,.txt,.md,.html,.htm"
                  aria-label="选择设计附件"
                  onChange={(event) => addAttachments(event.currentTarget.files)}
                />
                <button
                  className="chat-attachment-trigger"
                  type="button"
                  title="添加图片或参数文件"
                  aria-label="添加图片或参数文件"
                  disabled={!project || !!busy || !!state.activeTaskId}
                  onClick={() => attachmentInput.current?.click()}
                >
                  <Upload size={15} />
                </button>
                <input
                  aria-label="设计助手指令"
                  placeholder={project ? "例如：壁厚改为 2.4 mm" : undefined}
                  value={message}
                  onChange={(e) => setMessage(e.target.value)}
                  disabled={!project || !!busy || !!state.activeTaskId}
                />
                <button
                  type="submit"
                  title="执行指令"
                  aria-label="执行设计指令"
                  disabled={(!message.trim() && !pendingAttachments.length) || !project || !!busy || !!state.activeTaskId}
                >
                  {busy ? (
                    <LoaderCircle className="spin" size={16} />
                  ) : (
                    <Send size={16} />
                  )}
                </button>
              </form>
            </div>
          ) : (
            <div className="log-list" aria-live="polite">
              {state.operations.length > 0 && (
                <>
                  <div className="log-section-label">项目操作记录 · 服务端</div>
                  {state.operations.map((o) => (
                    <div
                      className={`log-row ${o.status === "failed" ? "error" : "info"}`}
                      key={o.id}
                    >
                      <time>
                        {new Date(o.created_at).toLocaleTimeString("zh-CN", {
                          hour12: false,
                        })}
                      </time>
                      {o.status === "failed" ? (
                        <CircleX size={12} />
                      ) : (
                        <CircleCheck size={12} />
                      )}
                      <span>
                        {o.actor === "user" ? "用户" : "AI"} · {o.tool} · v
                        {o.version} · {o.message}
                      </span>
                    </div>
                  ))}
                  <div className="log-section-label">本次会话</div>
                </>
              )}
              {state.logs.length ? (
                state.logs.map((l) => (
                  <div className={`log-row ${l.level}`} key={l.id}>
                    <time>{l.time}</time>
                    {l.level === "error" ? (
                      <CircleX size={12} />
                    ) : (
                      <CircleCheck size={12} />
                    )}
                    <span>{l.text}</span>
                  </div>
                ))
              ) : null}
            </div>
          )}
        </section>
      </main>
      <footer className="status-bar">
        <span>
          <i className={state.connected ? "online" : "offline"} />
          {state.connected ? "本机 CAD 服务已连接" : "本机 CAD 服务未连接"}
        </span>
        <span className="status-middle">
          {project?.geometry
            ? `OCCT · ${project.geometry.exact.solid_count} 个制造实体 · 几何 v${project.geometry.design_version}`
            : "等待设计任务"}
        </span>
        <span>
          mm <i /> {project ? "版本一致" : "—"} <i /> 工程预览
        </span>
      </footer>
      {dialog === "new" && (
        <Modal title="新建结构设计项目" onClose={() => setDialog(null)}>
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              await state.newProject(newName, newTemplate, newRequest);
              if (!useDesign.getState().error) setDialog(null);
            }}
          >
            <div className="modal-content">
              <label className="stacked-label">
                项目名称
                <input
                  autoFocus
                  required
                  maxLength={100}
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                />
              </label>
              <label className="stacked-label">
                起始项目
                <select value={newTemplate} onChange={(event) => setNewTemplate(event.target.value as "blank" | "enclosure")}>
                  <option value="blank">空白机械项目</option>
                  <option value="enclosure">电子设备外壳模板</option>
                </select>
              </label>
              <label className="stacked-label">
                设计需求（可选）
                <textarea rows={4} maxLength={12000} value={newRequest} onChange={(event) => setNewRequest(event.target.value)}
                  placeholder="系统只提取明确写出的条件。" />
              </label>
              <p className="muted small">
                {newTemplate === "blank"
                  ? "空白项目先保存需求与澄清项；添加外壳主体后才会生成 CAD 实体。"
                  : "模板会立即通过 OCCT 生成精确实体；其 ABS 与外壳尺寸只是未确认的起始假设。"}
              </p>
            </div>
            <footer>
              <button
                type="button"
                className="secondary"
                onClick={() => setDialog(null)}
              >
                取消
              </button>
              <button className="primary" disabled={!!busy}>
                {busy ? (
                  <LoaderCircle size={14} className="spin" />
                ) : (
                  <Plus size={14} />
                )}
                {newTemplate === "blank" ? "创建空白项目" : "创建并生成实体"}
              </button>
            </footer>
          </form>
        </Modal>
      )}
      {dialog === "add" && project && (
        <AddFeature topologySelection={selectedTopology} onClose={() => setDialog(null)}
          onPickTopology={() => { setFeatureTopologyPicking(true); setDialog(null); setTopologySelectionMode(true); setTransformMode("select"); }} />
      )}
      {dialog === "sketch" && project && <SketchEditorDialog topologySelection={selectedTopology}
        onClose={() => setDialog(null)} onPickFace={() => { setDialog(null); setTopologySelectionMode(true); setTransformMode("select"); }} />}
      {dialog === "parameters" && project && <NamedParametersDialog onClose={() => setDialog(null)} />}
      {dialog === "feature-order" && project && <FeatureOrderDialog disabled={draftActionsDisabled} onClose={() => setDialog(null)} />}
      {dialog === "step" && <StepImportDialog onClose={() => setDialog(null)} />}
      {dialog === "json" && <JsonImportDialog onClose={() => setDialog(null)} />}
      {dialog === "spec" && project && (
        <SpecDialog onClose={() => setDialog(null)} />
      )}
      {dialog === "brief" && project && (
        <BriefDialog onClose={() => setDialog(null)} />
      )}
      {dialog === "history" && project && (
        <HistoryDialog onClose={() => setDialog(null)} />
      )}
      {dialog === "candidates" && project && (
        <Candidates onClose={() => setDialog(null)} />
      )}
      {dialog === "agent" && (
        <AgentConfig onClose={() => setDialog(null)} onMode={setAgentMode} />
      )}
      {dialog === "drawing" && project && <DrawingAnnotationsDialog project={project} topologySelection={selectedTopology}
        onClose={() => setDialog(null)} />}
    </div>
  );
}
