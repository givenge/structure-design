import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { Box, Layers3, MousePointer2, Plus, RotateCcw } from "lucide-react";
import { useDesign } from "./store";
import type { BrepReference, DerivedEdgePoint, Feature, Geometry, Pose, StaticField } from "./schema";
import { createSectionCap } from "./section-cap";
import { featureTriangleIndices, isSelectedPartInstance } from "./featureHighlight";
import { pickTopologyVertex } from "./topologyPicking";
const emptyIds: string[] = [];
export type ViewOptions = {
  projection: "orthographic" | "perspective";
  preset: "iso" | "top" | "front" | "right";
  reset: number;
  grid: boolean;
  axes: boolean;
  clip: boolean;
  explode: boolean;
  opacity: number;
  bbox: boolean;
  dimensions: boolean;
};
export type TopologySelection = {
  designVersion: number;
  partId: string;
  partName: string;
  reference: BrepReference;
  edgePoint?: DerivedEdgePoint;
};
export default function Viewport({
  view,
  preview,
  transformMode = "select",
  topologySelectionMode = false,
  onTopologySelect,
}: {
  view: ViewOptions;
  preview?: { geometry: Geometry; features: Feature[]; name: string };
  transformMode?: "select" | "translate";
  topologySelectionMode?: boolean;
  onTopologySelect?: (selection: TopologySelection | null) => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const project = useDesign((s) => s.project),
    selectedId = useDesign((s) => s.selected),
    hiddenIds = useDesign((s) => s.hidden),
    select = useDesign((s) => s.select),
    busy = useDesign((s) => s.busy),
    connected = useDesign((s) => s.connected);
  const staticField = useDesign((s) => s.staticField), staticRun = useDesign((s) => s.staticAnalysisRun);
  const geometry = preview?.geometry ?? project?.geometry;
  const rollbackEmpty = !preview && !!project && project.rollback_before_feature_id !== null && !geometry;
  const features = preview?.features ?? project?.features;
  const selected = preview ? null : selectedId?.startsWith("instance:") ? selectedId.slice(9) : selectedId,
    hidden = preview ? emptyIds : hiddenIds;
  const hiddenParts = new Set(hidden);
  if (project && !preview) {
    let changed = true;
    while (changed) {
      changed = false;
      for (const instance of project.instances) {
        if (instance.parent_instance_id && hiddenParts.has(instance.parent_instance_id) && !hiddenParts.has(instance.instance_id)) {
          hiddenParts.add(instance.instance_id);
          changed = true;
        }
      }
    }
  }
  const saved = useRef<{
    position: THREE.Vector3;
    target: THREE.Vector3;
    zoom: number;
    view: string;
  } | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [selectedTopology, setSelectedTopology] = useState<TopologySelection | null>(null);
  const [topologyDetailsOpen, setTopologyDetailsOpen] = useState(true);
  useEffect(() => { setTopologyDetailsOpen(true); }, [selectedTopology?.reference.reference_id, topologySelectionMode]);
  useEffect(() => {
    setSelectedTopology(null);
    onTopologySelect?.(null);
  }, [project?.id, geometry?.design_version]);
  useEffect(() => {
    const part = geometry?.parts.find((item) => item.part_id === selectedTopology?.partId);
    if (selectedTopology && (!part || hiddenParts.has(part.part_id) || part.feature_ids.some((id) => hiddenParts.has(id)))) {
      setSelectedTopology(null);
      onTopologySelect?.(null);
    }
  }, [hidden, geometry, selectedTopology]);
  useEffect(() => {
    if (!container.current || !geometry) return;
    const host = container.current;
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
      setFailure(null);
    } catch {
      setFailure(
        "当前浏览器无法创建 WebGL 视口。请启用硬件加速或使用支持 WebGL 的浏览器。参数和导出仍可使用。",
      );
      return;
    }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.localClippingEnabled = true;
    renderer.setClearColor(0xe9eef2, 1);
    host.appendChild(renderer.domElement);
    const scene = new THREE.Scene();
    const selectedFeatureBounds = selected
      ? geometry.feature_bounds.filter((item) => item.feature_id === selected)
      : [];
    const selectedFeatureType = selected ? features?.find((feature) => feature.feature_id === selected)?.type : undefined;
    const focusedPart = selected ? geometry.parts.find(
      (part) => part.part_id === selected || part.feature_ids.includes(selected),
    ) : undefined;
    const focusBoxes = selectedFeatureBounds.map((item) => item.bbox);
    const bounds = focusBoxes.length
      ? {
          min: [0, 1, 2].map((axis) => Math.min(...focusBoxes.map((box) => box.min[axis]))) as [number, number, number],
          max: [0, 1, 2].map((axis) => Math.max(...focusBoxes.map((box) => box.max[axis]))) as [number, number, number],
        }
      : focusedPart?.bbox ?? geometry.bounding_box!;
    const center = new THREE.Vector3(...bounds.min)
      .add(new THREE.Vector3(...bounds.max))
      .multiplyScalar(0.5);
    const partSpan = focusedPart ? Math.max(...focusedPart.bbox.max.map((n, i) => n - focusedPart.bbox.min[i])) : 0;
    const span = Math.max(...bounds.max.map((n, i) => n - bounds.min[i]), partSpan * 0.55, 40);
    const distance = span * 2.3;
    const camera: THREE.PerspectiveCamera | THREE.OrthographicCamera =
      view.projection === "perspective"
        ? new THREE.PerspectiveCamera(36, 1, 0.1, 10000)
        : new THREE.OrthographicCamera(-span, span, span, -span, 0.1, 10000);
    camera.up.set(0, 0, 1);
    const viewKey = `${preview?.name ?? project?.id}-${view.projection}-${view.preset}-${view.reset}-${selected ?? ""}`;
    const directions = {
      iso: new THREE.Vector3(1, -1.35, 1.1),
      top: new THREE.Vector3(0.001, -0.001, 1),
      front: new THREE.Vector3(0, -1, 0.001),
      right: new THREE.Vector3(1, 0, 0.001),
    };
    camera.position
      .copy(center)
      .add(directions[view.preset].normalize().multiplyScalar(distance));
    camera.lookAt(center);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.target.copy(center);
    controls.enableDamping = true;
    controls.dampingFactor = 0.12;
    controls.minDistance = 5;
    controls.maxDistance = 2000;
    if (saved.current?.view === viewKey) {
      camera.position.copy(saved.current.position);
      camera.zoom = saved.current.zoom;
      controls.target.copy(saved.current.target);
    }
    const resize = () => {
      const width = host.clientWidth,
        height = host.clientHeight;
      renderer.setSize(width, height);
      const aspect = width / Math.max(height, 1);
      if (camera instanceof THREE.PerspectiveCamera) camera.aspect = aspect;
      else {
        camera.left = -span * 0.84 * aspect;
        camera.right = span * 0.84 * aspect;
        camera.top = span * 0.84;
        camera.bottom = -span * 0.84;
      }
      camera.updateProjectionMatrix();
    };
    const observer = new ResizeObserver(resize);
    observer.observe(host);
    resize();
    scene.add(new THREE.HemisphereLight(0xffffff, 0x8a9aa8, 2.6));
    const light = new THREE.DirectionalLight(0xffffff, 3.2);
    light.position.set(100, -180, 300);
    scene.add(light);
    const fill = new THREE.DirectionalLight(0xcbddea, 1.6);
    fill.position.set(-120, 100, 160);
    scene.add(fill);
    if (view.grid) {
      const grid = new THREE.GridHelper(500, 50, 0xb4c3ce, 0xd3dce3);
      grid.rotation.x = Math.PI / 2;
      grid.position.set(center.x, center.y, -0.5);
      scene.add(grid);
    }
    if (view.axes) {
      const axes = new THREE.AxesHelper(25);
      axes.position.set(-10, -10, 0);
      scene.add(axes);
    }
    const meshes: THREE.Mesh[] = [];
    const topologyEdges: THREE.LineSegments[] = [];
    const topologyPoints: THREE.Points[] = [];
    const sectionCaps: THREE.Mesh[] = [];
    const selectedPartId = selected;
    const visibleStaticField: StaticField | null = !preview && staticField && staticRun?.status === "completed"
      && staticRun.design_version === geometry.design_version && staticField.design_version === geometry.design_version
      ? staticField : null;
    const plane = new THREE.Plane(new THREE.Vector3(0, -1, 0), center.y);
    const addSectionCap = (source: THREE.BufferGeometry, position: THREE.Vector3, color: number, opacity: number) => {
      if (!view.clip) return;
      const capGeometry = createSectionCap(source, plane);
      if (!capGeometry) return;
      const cap = new THREE.Mesh(capGeometry, new THREE.MeshStandardMaterial({
        color: new THREE.Color(color).multiplyScalar(0.76), roughness: 0.78, metalness: 0.02,
        transparent: opacity < 1, opacity, side: THREE.DoubleSide,
        polygonOffset: true, polygonOffsetFactor: -1,
      }));
      cap.position.copy(position);
      scene.add(cap);
      sectionCaps.push(cap);
      cap.add(new THREE.LineSegments(new THREE.EdgesGeometry(capGeometry, 1), new THREE.LineBasicMaterial({
        color: 0x526b7c, transparent: true, opacity: 0.85,
      })));
    };
    for (const part of geometry.parts) {
      if (hiddenParts.has(part.part_id) || part.feature_ids.some((id) => hiddenParts.has(id))) continue;
      if (visibleStaticField?.instance_id === part.part_id) continue;
      const selectedPart = isSelectedPartInstance(selectedId, part.part_id)
        || (part.part_id === selectedPartId
          && ["shell", "lid", "component", "stock", "sheet_blank"].includes(selectedFeatureType ?? ""));
      const selectedFeature = !!selectedPartId && part.feature_ids.includes(selectedPartId);
      const selectedFeatureBound = selectedFeatureBounds.find((item) => item.part_id === part.part_id);
      const isLid = part.feature_ids.some(
        (id) => features?.find((f) => f.feature_id === id)?.type === "lid",
      );
      const meshGeometry = new THREE.BufferGeometry();
      meshGeometry.setAttribute(
        "position",
        new THREE.Float32BufferAttribute(part.mesh.vertices, 3),
      );
      meshGeometry.setIndex(part.mesh.triangles);
      meshGeometry.computeVertexNormals();
      const envelope = part.kind === "envelope";
      const color = selectedPart
        ? 0xf0a33a
        : envelope
          ? /pcb/i.test(part.name)
            ? 0x638b80
            : 0x8c98a8
          : isLid
            ? 0xbdcbd4
            : 0xb6c5cf;
      const opacity = envelope ? Math.min(view.opacity, 0.76) : view.opacity;
      const material = new THREE.MeshStandardMaterial({
        color,
        emissive: selectedPart ? 0x59350e : 0x000000,
        emissiveIntensity: selectedPart ? 0.55 : 0,
        metalness: envelope ? 0.04 : 0.12,
        roughness: envelope ? 0.57 : 0.43,
        transparent: opacity < 1,
        opacity,
        side: THREE.DoubleSide,
        clippingPlanes: view.clip ? [plane] : [],
        polygonOffset: true,
        polygonOffsetFactor: 1,
        polygonOffsetUnits: 1,
      });
      const mesh = new THREE.Mesh(meshGeometry, material);
      mesh.userData.featureId = part.feature_ids[0];
      mesh.userData.partId = part.part_id;
      mesh.position.z = isLid && view.explode ? 28 : 0;
      scene.add(mesh);
      meshes.push(mesh);
      addSectionCap(meshGeometry, mesh.position, color, opacity);
      if (!selectedPart && selectedFeatureBound) {
        // The final fused mesh has no face-to-feature map, so constrain the visual overlay to the CAD feature bounds.
        const indices = featureTriangleIndices(part.mesh.vertices, part.mesh.triangles, selectedFeatureBound.bbox);
        if (indices.length) {
          const featureGeometry = new THREE.BufferGeometry();
          featureGeometry.setAttribute("position", meshGeometry.getAttribute("position"));
          featureGeometry.setIndex(indices);
          featureGeometry.computeVertexNormals();
          const featureMesh = new THREE.Mesh(featureGeometry, new THREE.MeshStandardMaterial({
            color: 0xf0a33a, emissive: 0x59350e, emissiveIntensity: 0.55,
            metalness: 0.12, roughness: 0.43, transparent: opacity < 1, opacity,
            side: THREE.DoubleSide, clippingPlanes: view.clip ? [plane] : [],
            polygonOffset: true, polygonOffsetFactor: -1, polygonOffsetUnits: -1,
          }));
          featureMesh.position.copy(mesh.position);
          featureMesh.renderOrder = 2;
          scene.add(featureMesh);
        }
      }
      const edges = new THREE.LineSegments(
        new THREE.EdgesGeometry(meshGeometry, 26),
        new THREE.LineBasicMaterial({
          color: selectedPart ? 0x9a4f0c : envelope ? 0x52666a : 0x718391,
          transparent: true,
          opacity: selectedPart ? 1 : 0.42,
          clippingPlanes: view.clip ? [plane] : [],
        }),
      );
      edges.visible = !topologySelectionMode;
      mesh.add(edges);
      if (topologySelectionMode && part.mesh.edge_segments.length) {
        const edgeGeometry = new THREE.BufferGeometry();
        edgeGeometry.setAttribute("position", new THREE.Float32BufferAttribute(part.mesh.edge_segments, 3));
        const edgeOverlay = new THREE.LineSegments(edgeGeometry, new THREE.LineBasicMaterial({
          color: 0x426d89, transparent: true, opacity: 0.9,
          clippingPlanes: view.clip ? [plane] : [],
        }));
        edgeOverlay.position.z = mesh.position.z;
        edgeOverlay.userData.partId = part.part_id;
        edgeOverlay.userData.referenceIndices = part.mesh.edge_reference_indices;
        scene.add(edgeOverlay);
        topologyEdges.push(edgeOverlay);
      }
      if (topologySelectionMode) {
        const references = part.topology_refs.map((reference, index) => ({ reference, index }))
          .filter(({ reference }) => reference.kind === "vertex");
        if (references.length) {
          const pointGeometry = new THREE.BufferGeometry();
          pointGeometry.setAttribute("position", new THREE.Float32BufferAttribute(
            references.flatMap(({ reference }) => reference.point_mm), 3));
          pointGeometry.setAttribute("color", new THREE.Float32BufferAttribute(references.flatMap(({ reference }) => {
            const selected = selectedTopology?.partId === part.part_id
              && selectedTopology.reference.reference_id === reference.reference_id;
            return new THREE.Color(selected ? 0xff8124 : 0x426d89).toArray();
          }), 3));
          const pointOverlay = new THREE.Points(pointGeometry, new THREE.PointsMaterial({
            size: 7, sizeAttenuation: false, vertexColors: true, depthWrite: false,
            clippingPlanes: view.clip ? [plane] : [],
          }));
          pointOverlay.position.copy(mesh.position);
          pointOverlay.userData.partId = part.part_id;
          pointOverlay.userData.referenceIndices = references.map(({ index }) => index);
          scene.add(pointOverlay);
          topologyPoints.push(pointOverlay);
        }
      }
      if (topologySelectionMode && selectedTopology?.partId === part.part_id && selectedTopology.edgePoint) {
        const markerGeometry = new THREE.BufferGeometry();
        markerGeometry.setAttribute("position", new THREE.Float32BufferAttribute(selectedTopology.edgePoint.point_mm, 3));
        const marker = new THREE.Points(markerGeometry, new THREE.PointsMaterial({
          color: 0xff8124, size: 11, sizeAttenuation: false, depthWrite: false, depthTest: false, transparent: true,
          clippingPlanes: view.clip ? [plane] : [],
        }));
        marker.position.copy(mesh.position);
        // Keep the selected mathematical point above coplanar feature highlights.
        marker.renderOrder = 4;
        scene.add(marker);
      }
      if (view.bbox || (selectedPart || selectedFeature) && !selectedFeatureBound) {
        const box = new THREE.Box3(
          new THREE.Vector3(...part.bbox.min),
          new THREE.Vector3(...part.bbox.max),
        );
        box.translate(mesh.position);
        scene.add(
          new THREE.Box3Helper(box, selectedPart ? 0xff8124 : 0x91a4b2),
        );
      }
    }
    for (const item of selectedFeatureBounds) {
      const box = new THREE.Box3(new THREE.Vector3(...item.bbox.min), new THREE.Vector3(...item.bbox.max));
      const helper = new THREE.Box3Helper(box, 0xff8124);
      (helper.material as THREE.LineBasicMaterial).depthTest = false;
      helper.renderOrder = 3;
      scene.add(helper);
    }
    if (visibleStaticField) {
      const heatGeometry = new THREE.BufferGeometry();
      heatGeometry.setAttribute("position", new THREE.Float32BufferAttribute(visibleStaticField.positions_mm, 3));
      heatGeometry.setIndex(new THREE.Uint32BufferAttribute(visibleStaticField.triangle_indices, 1));
      const colors = new Float32Array(visibleStaticField.von_mises_pa.length * 3);
      const span = Math.max(visibleStaticField.maximum_von_mises_pa - visibleStaticField.minimum_von_mises_pa, 1e-12);
      const color = new THREE.Color();
      for (let index = 0; index < visibleStaticField.von_mises_pa.length; index++) {
        const normalized = Math.max(0, Math.min(1,
          (visibleStaticField.von_mises_pa[index] - visibleStaticField.minimum_von_mises_pa) / span));
        color.setHSL((1 - normalized) * 0.66, 0.95, 0.5);
        color.toArray(colors, index * 3);
      }
      heatGeometry.setAttribute("color", new THREE.Float32BufferAttribute(colors, 3));
      heatGeometry.computeVertexNormals();
      const heatMesh = new THREE.Mesh(heatGeometry, new THREE.MeshStandardMaterial({
        vertexColors: true, roughness: 0.52, metalness: 0.02, side: THREE.DoubleSide,
        clippingPlanes: view.clip ? [plane] : [],
        polygonOffset: true, polygonOffsetFactor: -1,
      }));
      heatMesh.userData.partId = visibleStaticField.instance_id;
      scene.add(heatMesh);
      meshes.push(heatMesh);
      addSectionCap(heatGeometry, heatMesh.position, 0x8ca3b5, 1);
    }
    const raycaster = new THREE.Raycaster(),
      pointer = new THREE.Vector2();
    let down = [0, 0];
    let drag: { mesh: THREE.Mesh; plane: THREE.Plane; start: THREE.Vector3; position: THREE.Vector3; instanceId: string; pose: Pose } | null = null;
    const rayFor = (event: PointerEvent) => {
      const rect = renderer.domElement.getBoundingClientRect();
      pointer.set(((event.clientX - rect.left) / rect.width) * 2 - 1,
        (-(event.clientY - rect.top) / rect.height) * 2 + 1);
      raycaster.setFromCamera(pointer, camera);
      const viewHeight = camera instanceof THREE.OrthographicCamera
        ? (camera.top - camera.bottom) / camera.zoom
        : 2 * camera.position.distanceTo(controls.target) * Math.tan(THREE.MathUtils.degToRad(camera.fov / 2));
      raycaster.params.Line.threshold = Math.max(viewHeight / Math.max(rect.height, 1) * 5, 0.02);
    };
    const pointerDown = (event: PointerEvent) => {
      down = [event.clientX, event.clientY];
      if (preview || topologySelectionMode || transformMode !== "translate" || !selectedPartId || event.button !== 0) return;
      const instance = project?.instances.find((item) => item.instance_id === selectedPartId);
      if (!instance) return;
      rayFor(event);
      const hit = raycaster.intersectObjects(meshes, false).find((item) => item.object.userData.partId === selectedPartId);
      if (!hit) return;
      const normal = camera.getWorldDirection(new THREE.Vector3());
      const dragPlane = new THREE.Plane().setFromNormalAndCoplanarPoint(normal, hit.point);
      const start = raycaster.ray.intersectPlane(dragPlane, new THREE.Vector3());
      if (!start) return;
      drag = { mesh: hit.object as THREE.Mesh, plane: dragPlane, start,
        position: (hit.object as THREE.Mesh).position.clone(), instanceId: instance.instance_id,
        pose: structuredClone(instance.pose) };
      controls.enabled = false;
      event.preventDefault();
      event.stopPropagation();
      renderer.domElement.setPointerCapture(event.pointerId);
    };
    const pointerMove = (event: PointerEvent) => {
      if (!drag) return;
      event.preventDefault();
      event.stopPropagation();
      rayFor(event);
      const point = raycaster.ray.intersectPlane(drag.plane, new THREE.Vector3());
      if (point) drag.mesh.position.copy(drag.position).add(point.sub(drag.start));
    };
    const pointerUp = async (event: PointerEvent) => {
      if (drag) {
        const current = drag;
        drag = null;
        controls.enabled = true;
        event.preventDefault();
        event.stopPropagation();
        const worldDelta = current.mesh.position.clone().sub(current.position);
        if (worldDelta.length() < 0.1) {
          current.mesh.position.copy(current.position);
          return;
        }
        const ancestors = [];
        let parentId = project?.instances.find((item) => item.instance_id === current.instanceId)?.parent_instance_id;
        while (parentId) {
          const parent = project?.instances.find((item) => item.instance_id === parentId);
          if (!parent) break;
          ancestors.push(parent);
          parentId = parent.parent_instance_id;
        }
        const parentRotation = new THREE.Quaternion();
        for (const parent of ancestors.reverse()) {
          const [x, y, z, w] = parent.pose.rotation_xyzw;
          parentRotation.multiply(new THREE.Quaternion(x, y, z, w));
        }
        const localDelta = worldDelta.applyQuaternion(parentRotation.invert());
        const pose: Pose = { ...current.pose, translation_mm: current.pose.translation_mm.map((value, axis) => value + localDelta.getComponent(axis)) as Pose["translation_mm"] };
        const result = await useDesign.getState().tool("update_part_instance_pose", { instance_id: current.instanceId, pose }, `拖动定位 ${current.mesh.userData.partId}`);
        if (result === undefined) current.mesh.position.copy(current.position);
        return;
      }
      if (preview) return;
      if (
        Math.hypot(event.clientX - down[0], event.clientY - down[1]) > 5 ||
        event.button !== 0
      )
        return;
      rayFor(event);
      if (topologySelectionMode) {
        const visible = (hit: THREE.Intersection) => !view.clip || plane.distanceToPoint(hit.point) >= 0;
        const rect = renderer.domElement.getBoundingClientRect();
        const pixelDistance = (point: THREE.Vector3) => {
          const projected = point.clone().project(camera);
          return Math.hypot((projected.x - pointer.x) * rect.width / 2, (projected.y - pointer.y) * rect.height / 2);
        };
        const edgeHit = raycaster.intersectObjects(topologyEdges, false).filter(visible)
          .sort((left, right) => pixelDistance(left.point) - pixelDistance(right.point) || left.distance - right.distance)[0];
        const edgePixels = edgeHit ? pixelDistance(edgeHit.point) : Infinity;
        const pointHit = pickTopologyVertex(topologyPoints, [...meshes, ...sectionCaps], camera, pointer, rect.width, rect.height,
          view.clip ? plane : undefined);
        const pointPart = pointHit && geometry.parts.find((item) => item.part_id === pointHit.object.userData.partId);
        const pointReference = pointHit && pointPart?.topology_refs[pointHit.referenceIndex];
        const pointPixels = pointHit && pointReference
          ? pixelDistance(new THREE.Vector3(...pointReference.point_mm).applyMatrix4(pointHit.object.matrixWorld))
          : Infinity;
        if (pointHit && pointPart && pointReference && pointPixels <= edgePixels) {
          const selection = {
            designVersion: geometry.design_version, partId: pointPart.part_id, partName: pointPart.name, reference: pointReference,
          };
          setSelectedTopology(selection);
          onTopologySelect?.(selection);
          return;
        }
        if (edgeHit) {
          const edgeObject = edgeHit.object as THREE.LineSegments;
          const part = geometry.parts.find((item) => item.part_id === edgeObject.userData.partId);
          const segment = Math.floor((edgeHit.index ?? -1) / 2);
          const referenceIndex = edgeObject.userData.referenceIndices?.[segment];
          const reference = part?.topology_refs[referenceIndex];
          const selection = reference ? {
            designVersion: geometry.design_version, partId: part.part_id, partName: part.name, reference,
          } : null;
          setSelectedTopology(selection);
          onTopologySelect?.(selection);
          return;
        }
        const faceHit = raycaster.intersectObjects(meshes, false).find(visible);
        const faceObject = faceHit?.object as THREE.Mesh | undefined;
        const part = geometry.parts.find((item) => item.part_id === faceObject?.userData.partId);
        const referenceIndex = part?.mesh.triangle_reference_indices[faceHit?.faceIndex ?? -1];
        const reference = referenceIndex === undefined ? undefined : part?.topology_refs[referenceIndex];
        const selection = reference ? {
          designVersion: geometry.design_version, partId: part!.part_id, partName: part!.name, reference,
        } : null;
        setSelectedTopology(selection);
        onTopologySelect?.(selection);
        return;
      }
      const hits = raycaster
        .intersectObjects(meshes, false)
        .filter((h) => !view.clip || plane.distanceToPoint(h.point) >= 0);
      const partId = hits[0]?.object.userData.partId;
      select(partId && project?.instances.some((instance) => instance.instance_id === partId)
        ? `instance:${partId}` : hits[0]?.object.userData.featureId ?? null);
    };
    const pointerCancel = () => {
      if (!drag) return;
      drag.mesh.position.copy(drag.position);
      drag = null;
      controls.enabled = true;
    };
    renderer.domElement.addEventListener("pointerdown", pointerDown, true);
    renderer.domElement.addEventListener("pointermove", pointerMove, true);
    renderer.domElement.addEventListener("pointerup", pointerUp, true);
    renderer.domElement.addEventListener("pointercancel", pointerCancel, true);
    renderer.setAnimationLoop(() => {
      controls.update();
      renderer.render(scene, camera);
    });
    return () => {
      saved.current = {
        position: camera.position.clone(),
        target: controls.target.clone(),
        zoom: camera.zoom,
        view: viewKey,
      };
      observer.disconnect();
      renderer.setAnimationLoop(null);
      controls.dispose();
      scene.traverse((object) => {
        if (
          object instanceof THREE.Mesh ||
          object instanceof THREE.LineSegments || object instanceof THREE.Points
        ) {
          object.geometry.dispose();
          const mats = Array.isArray(object.material)
            ? object.material
            : [object.material];
          mats.forEach((m) => m.dispose());
        }
      });
      renderer.dispose();
      renderer.forceContextLoss();
      renderer.domElement.removeEventListener("pointerdown", pointerDown, true);
      renderer.domElement.removeEventListener("pointermove", pointerMove, true);
      renderer.domElement.removeEventListener("pointerup", pointerUp, true);
      renderer.domElement.removeEventListener("pointercancel", pointerCancel, true);
      renderer.domElement.remove();
    };
  // The raw ID distinguishes a feature from its instance when both share the same normalized ID.
  }, [geometry, selected, selectedId, hidden, select, view, features, preview, transformMode, project, topologySelectionMode,
    staticField, staticRun?.status, staticRun?.design_version, selectedTopology]);
  const dims = geometry?.bounding_box.max.map(
    (n, i) => n - geometry.bounding_box.min[i],
  );
  return (
    <div className="viewport-wrap">
      <div
        ref={container}
        className={`viewport-canvas ${transformMode === "translate" ? "translate-mode" : ""}`}
        aria-label="三维参数化模型视口"
      />
      <div className="viewport-heading">
        <span className="tiny-label">DESIGN SPACE</span>
        <strong>{preview?.name ?? project?.name ?? "参数化结构工作台"}</strong>
        <span>
          {view.projection === "orthographic" ? "正交投影" : "透视投影"} ·{" "}
          {view.clip
            ? "剖切 · 显示网格封口"
            : view.explode
              ? "爆炸展示 · 盖板 +28 mm"
              : "装配位置"}
        </span>
      </div>
      <div className="viewport-badge">
        <span
          className={geometry?.exact.valid ? "status-dot" : "status-dot idle"}
        />
        {geometry?.exact.valid ? "精确 B-rep · 内核已验证" : rollbackEmpty ? "此位置没有几何" : "等待精确几何"}
      </div>
      {topologySelectionMode && !preview && (
        <div className="topology-selection-panel" role="status" aria-live="polite">
          <div className="topology-selection-heading"><strong>面 / 边 / 顶点定位 · v{geometry?.design_version ?? "—"}</strong>
            <button type="button" className="text-button" aria-expanded={topologyDetailsOpen}
              onClick={() => setTopologyDetailsOpen((open) => !open)}>{topologyDetailsOpen ? "收起定位详情" : "展开定位详情"}</button>
          </div>
          {!topologyDetailsOpen && selectedTopology && <span>
            {selectedTopology.edgePoint ? selectedTopology.edgePoint.point_role === "center" ? "派生圆心" : "派生端点" : "参考点"}：{(selectedTopology.edgePoint?.point_mm ?? selectedTopology.reference.point_mm).map((value) => value.toFixed(3)).join(", ")} mm
          </span>}
          {topologyDetailsOpen && <>
          {selectedTopology ? <>
            <span>{selectedTopology.partName} · {selectedTopology.reference.kind === "face" ? "面" : selectedTopology.reference.kind === "edge" ? "边" : "顶点"} · {selectedTopology.reference.geometry_type}</span>
            <span>{selectedTopology.edgePoint ? selectedTopology.edgePoint.point_role === "center" ? "派生圆心" : "派生端点" : "参考点"}：{(selectedTopology.edgePoint?.point_mm ?? selectedTopology.reference.point_mm).map((value) => value.toFixed(3)).join(", ")} mm</span>
            {selectedTopology.reference.area_mm2 != null && <span>面积：{selectedTopology.reference.area_mm2.toFixed(3)} mm²</span>}
            {selectedTopology.reference.length_mm != null && <span>长度：{selectedTopology.reference.length_mm.toFixed(3)} mm</span>}
            {selectedTopology.reference.kind === "edge" && selectedTopology.reference.derived_points.length > 0 && <>
              {selectedTopology.reference.derived_points.map((derived, index) => <button key={`${derived.point_role}-${index}`}
                type="button" aria-pressed={selectedTopology.edgePoint === derived}
                disabled={!selectedTopology.reference.selectable || selectedTopology.reference.source_status !== "unique"
                  || selectedTopology.reference.source_keys?.length !== 1 || derived.source_status !== "unique"}
                onClick={() => {
                  const selection = { ...selectedTopology, edgePoint: derived };
                  setSelectedTopology(selection); onTopologySelect?.(selection);
                }}>{derived.point_role === "center" ? "派生圆心" : `派生端点 ${index + 1}`}</button>)}
              {selectedTopology.edgePoint && <button type="button" onClick={() => {
                const selection = { ...selectedTopology, edgePoint: undefined };
                setSelectedTopology(selection); onTopologySelect?.(selection);
              }}>选择整条边</button>}
              {selectedTopology.reference.derived_points.some((derived) => derived.source_status !== "unique")
                && <small>部分派生点来源不唯一，不能创建关联点基准或位置标注。</small>}
            </>}
            <code>{selectedTopology.reference.reference_id}</code>
            {!selectedTopology.reference.selectable && <small>该签名对应多个 B-rep 子形状，不能安全地唯一引用。</small>}
            {selectedTopology.reference.kind === "vertex" && (selectedTopology.reference.source_status !== "unique"
              || selectedTopology.reference.source_keys?.length !== 1)
              && <small>该顶点没有唯一可证明的来源，不能创建关联点基准。</small>}
          </> : <span>点击实体面、边或顶点以查看当前修订的 B-rep 引用。</span>}
          <small>引用绑定 v{geometry?.design_version ?? "—"}；设计修订变化后必须重新选取。</small>
          </>}
        </div>
      )}
      {!geometry && !busy && (
        <div className="viewport-empty">
          <div className="empty-symbol">
            <Box size={42} />
          </div>
          {(!rollbackEmpty || !connected) && <button
            className="primary"
            onClick={() =>
              connected
                ? void useDesign.getState().newProject()
                : void useDesign.getState().init()
            }
          >
            {connected ? <Plus size={15} /> : <RotateCcw size={15} />}{" "}
            {connected ? "创建结构项目" : "连接本机服务"}
          </button>}
        </div>
      )}
      {failure && (
        <div className="viewport-empty">
          <p>{failure}</p>
        </div>
      )}
      <div className="viewport-bottom">
        <div className="view-dimensions">
          {view.dimensions && dims && (
            <>
              <span>
                实体总包围尺寸 <em>mm</em>
              </span>
              <strong>
                {dims.map((n) => Number(n.toFixed(2))).join(" × ")}
              </strong>
              <small>不含爆炸位移 · 非制造工程图</small>
            </>
          )}
        </div>
        <div className="axis-triad">
          <i className="axis-z">Z</i>
          <i className="axis-y">Y</i>
          <i className="axis-x">X</i>
          <span />
        </div>
      </div>
      <div className="viewport-hint">
        <MousePointer2 size={12} /> {topologySelectionMode ? "左键选取精确 B-rep 面 / 边 / 顶点" : "左键旋转 / 选择"} <span>·</span> 右键平移{" "}
        <span>·</span> 滚轮缩放
      </div>
      {busy && !preview && (
        <div className="computing">
          <Layers3 size={15} className="spin-slow" />
          <span>{busy}…</span>
          <small>保留最近一次有效模型</small>
        </div>
      )}
    </div>
  );
}
