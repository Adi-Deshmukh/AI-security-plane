import * as THREE from "three";

import {
  DEPTH_LANES,
  FIX_LANE_Z,
  FORK_X,
  GRAPH_NODES,
  MERGE_X,
  isReached,
  type GraphNode,
  type NodeKind,
} from "./graph-data";

/**
 * Imperative three.js scene for the hero commit graph. Loaded lazily by the
 * hero, so three.js never ships in the initial bundle. The scene renders only
 * what changed: it eases toward targets set from scroll and pointer, and
 * stops rendering once everything has settled.
 */

const INK = 0x171716;
const INK_800 = 0x2e2e2c;
const RAIL = 0xb5b4af;
const PAPER = 0xfafaf9;

const KIND_COLOR: Record<NodeKind, number> = {
  commit: INK_800,
  finding: 0xb42318,
  proposal: INK,
  passed: 0x1f7a4d,
  neutral: 0x8a8985,
  merge: INK,
};

export interface ProjectedNode {
  id: string;
  x: number;
  y: number;
  reached: boolean;
}

export interface GraphScene {
  setDraw(draw: number): void;
  setPointer(x: number, y: number): void;
  resize(width: number, height: number): void;
  /** Screen positions (CSS px, canvas-relative) after the last render */
  projected(): ProjectedNode[];
  /** Called after each rendered frame */
  onFrame(cb: () => void): void;
  dispose(): void;
}

interface NodeView {
  node: GraphNode;
  at: number;
  group: THREE.Group;
  materials: THREE.MeshStandardMaterial[];
  pos: THREE.Vector3;
  shown: number;
}

function buildBranchPath(): THREE.CurvePath<THREE.Vector3> {
  const z = FIX_LANE_Z;
  const firstFix = GRAPH_NODES.find((n) => n.lane === "fix");
  const fixNodes = GRAPH_NODES.filter((n) => n.lane === "fix");
  const lastFix = fixNodes[fixNodes.length - 1];
  const startX = firstFix?.x ?? 1;
  const endX = lastFix?.x ?? 7;

  const path = new THREE.CurvePath<THREE.Vector3>();
  path.add(
    new THREE.CubicBezierCurve3(
      new THREE.Vector3(FORK_X, 0, 0),
      new THREE.Vector3(FORK_X + 1.5, 0, 0),
      new THREE.Vector3(startX - 1.5, 0, z),
      new THREE.Vector3(startX, 0, z),
    ),
  );
  path.add(new THREE.LineCurve3(new THREE.Vector3(startX, 0, z), new THREE.Vector3(endX, 0, z)));
  path.add(
    new THREE.CubicBezierCurve3(
      new THREE.Vector3(endX, 0, z),
      new THREE.Vector3(endX + 1.4, 0, z),
      new THREE.Vector3(MERGE_X - 1.4, 0, 0),
      new THREE.Vector3(MERGE_X, 0, 0),
    ),
  );
  return path;
}

/** Arc-length fraction along the branch where each node sits */
function arcFractions(path: THREE.CurvePath<THREE.Vector3>): Map<string, number> {
  const lengths = path.getCurveLengths();
  const total = path.getLength();
  const firstLen = lengths[0] ?? 0;
  const fixNodes = GRAPH_NODES.filter((n) => n.lane === "fix");
  const startX = fixNodes[0]?.x ?? 1;
  const at = new Map<string, number>();
  for (const node of GRAPH_NODES) {
    if (node.kind === "merge") at.set(node.id, 1);
    else if (node.lane === "main") at.set(node.id, 0);
    else at.set(node.id, (firstLen + (node.x - startX)) / total);
  }
  return at;
}

function nodeMesh(node: GraphNode): { group: THREE.Group; materials: THREE.MeshStandardMaterial[] } {
  const group = new THREE.Group();
  const material = new THREE.MeshStandardMaterial({
    color: KIND_COLOR[node.kind],
    roughness: 0.45,
    metalness: 0.05,
    transparent: true,
  });
  // Hollow rings mean "nothing happened yet": the merge that waits for a
  // human, and the check that did not run. Solid nodes are things that did.
  if (node.kind === "merge" || node.kind === "neutral") {
    const ring = new THREE.Mesh(
      new THREE.TorusGeometry(node.kind === "merge" ? 0.42 : 0.3, 0.08, 20, 64),
      material,
    );
    ring.castShadow = true;
    group.add(ring);
  } else {
    const sphere = new THREE.Mesh(
      new THREE.SphereGeometry(node.kind === "finding" ? 0.36 : 0.3, 40, 24),
      material,
    );
    sphere.castShadow = true;
    group.add(sphere);
  }
  return { group, materials: [material] };
}

export function createGraphScene(canvas: HTMLCanvasElement): GraphScene {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.outputColorSpace = THREE.SRGBColorSpace;

  const scene = new THREE.Scene();
  scene.fog = new THREE.Fog(PAPER, 18, 40);

  const camera = new THREE.PerspectiveCamera(28, 1, 0.1, 120);

  scene.add(new THREE.HemisphereLight(0xffffff, 0xd9d7d1, 1.9));
  const sun = new THREE.DirectionalLight(0xffffff, 1.5);
  sun.position.set(5, 12, 7);
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  sun.shadow.camera.left = -16;
  sun.shadow.camera.right = 16;
  sun.shadow.camera.top = 10;
  sun.shadow.camera.bottom = -10;
  sun.shadow.radius = 6;
  scene.add(sun);

  const ground = new THREE.Mesh(
    new THREE.PlaneGeometry(80, 40),
    new THREE.ShadowMaterial({ opacity: 0.09 }),
  );
  ground.rotation.x = -Math.PI / 2;
  ground.position.y = -0.46;
  ground.receiveShadow = true;
  scene.add(ground);

  const disposables: { dispose(): void }[] = [];
  const track = <T extends { dispose(): void }>(item: T): T => {
    disposables.push(item);
    return item;
  };

  // Main line: history on the left, the future fading into the fog on the right.
  const mainGeom = track(
    new THREE.TubeGeometry(
      new THREE.LineCurve3(new THREE.Vector3(-30, 0, 0), new THREE.Vector3(30, 0, 0)),
      8,
      0.05,
      12,
    ),
  );
  const mainMat = track(new THREE.MeshStandardMaterial({ color: INK_800, roughness: 0.6 }));
  const main = new THREE.Mesh(mainGeom, mainMat);
  main.castShadow = true;
  scene.add(main);

  // Depth lanes: other branches of the same repository, quieter with distance.
  DEPTH_LANES.forEach((lane, laneIndex) => {
    const mat = track(
      new THREE.MeshStandardMaterial({
        color: RAIL,
        roughness: 0.7,
        transparent: true,
        opacity: lane.opacity,
      }),
    );
    const geom = track(
      new THREE.TubeGeometry(
        new THREE.LineCurve3(new THREE.Vector3(-34, 0, lane.z), new THREE.Vector3(34, 0, lane.z)),
        4,
        0.04,
        8,
      ),
    );
    scene.add(new THREE.Mesh(geom, mat));
    const dotGeom = track(new THREE.SphereGeometry(0.24, 24, 16));
    for (let i = -12; i <= 12; i += 1) {
      // Deterministic, uneven spacing so the lanes read as real history.
      const x = i * 2.7 + ((i * 7 + laneIndex * 3) % 5) * 0.35;
      const dot = new THREE.Mesh(dotGeom, mat);
      dot.position.set(x, 0, lane.z);
      scene.add(dot);
    }
  });

  // Fix branch: a ghost of the whole route, and the solid route drawn by scroll.
  const branchPath = buildBranchPath();
  const at = arcFractions(branchPath);
  const TUBULAR = 360;
  const RADIAL = 12;
  const ghostGeom = track(new THREE.TubeGeometry(branchPath, TUBULAR, 0.045, RADIAL));
  const ghostMat = track(
    new THREE.MeshStandardMaterial({ color: INK, transparent: true, opacity: 0.12 }),
  );
  scene.add(new THREE.Mesh(ghostGeom, ghostMat));
  const branchGeom = track(new THREE.TubeGeometry(branchPath, TUBULAR, 0.06, RADIAL));
  const branchMat = track(new THREE.MeshStandardMaterial({ color: INK, roughness: 0.5 }));
  const branch = new THREE.Mesh(branchGeom, branchMat);
  branch.castShadow = true;
  branchGeom.setDrawRange(0, 0);
  scene.add(branch);

  const views: NodeView[] = GRAPH_NODES.map((node) => {
    const { group, materials } = nodeMesh(node);
    materials.forEach((m) => track(m));
    group.children.forEach((child) => {
      if (child instanceof THREE.Mesh) track(child.geometry as THREE.BufferGeometry);
    });
    const pos = new THREE.Vector3(node.x, 0, node.lane === "fix" ? FIX_LANE_Z : 0);
    group.position.copy(pos);
    scene.add(group);
    return { node, at: at.get(node.id) ?? 0, group, materials, pos, shown: 0 };
  });

  let width = 1;
  let height = 1;
  let draw = 0;
  let drawShown = 0;
  const pointer = new THREE.Vector2(0, 0);
  const pointerShown = new THREE.Vector2(0, 0);
  let frame = 0;
  let disposed = false;
  let frameCb: (() => void) | null = null;
  let projectedCache: ProjectedNode[] = [];
  const tmp = new THREE.Vector3();
  const lookAt = new THREE.Vector3();

  const placeCamera = () => {
    const wide = width / height;
    const narrow = wide < 0.9;
    // Follow the head of the branch as it draws.
    const followX = -3.2 + drawShown * 9;
    lookAt.set(followX + pointerShown.x * 0.6, 0, FIX_LANE_Z * 0.45);
    const distance = narrow ? 30 : 19;
    if (scene.fog instanceof THREE.Fog) {
      scene.fog.near = distance + 1;
      scene.fog.far = distance + 22;
    }
    camera.position.set(
      lookAt.x - 2.4 + pointerShown.x * 1.2,
      (narrow ? 13 : 8.2) - pointerShown.y * 0.8,
      lookAt.z + distance,
    );
    camera.lookAt(lookAt);
    // Shift the frame so the graph sits right of and below the headline.
    if (narrow) {
      // Phones: the copy fills the top, so the graph sits in the lower third.
      camera.setViewOffset(width, height, 0, -height * 0.3, width, height);
    } else {
      camera.setViewOffset(width, height, -width * 0.2, -height * 0.3, width, height);
    }
    camera.updateProjectionMatrix();
  };

  const render = () => {
    frame = 0;
    if (disposed) return;
    let moving = false;

    const drawDelta = draw - drawShown;
    drawShown += drawDelta * 0.12;
    if (Math.abs(drawDelta) > 0.0005) moving = true;
    else drawShown = draw;

    pointerShown.lerp(pointer, 0.08);
    if (pointerShown.distanceTo(pointer) > 0.002) moving = true;

    const segments = Math.floor(drawShown * TUBULAR);
    branchGeom.setDrawRange(0, segments * RADIAL * 6);

    for (const view of views) {
      const target = isReached(drawShown, view.at) ? 1 : 0;
      const delta = target - view.shown;
      view.shown += delta * 0.16;
      if (Math.abs(delta) > 0.002) moving = true;
      else view.shown = target;
      const s = 0.72 + view.shown * 0.28;
      view.group.scale.setScalar(s);
      for (const m of view.materials) m.opacity = 0.16 + view.shown * 0.84;
    }

    placeCamera();
    renderer.render(scene, camera);

    projectedCache = views.map((view) => {
      tmp.copy(view.pos).project(camera);
      return {
        id: view.node.id,
        x: ((tmp.x + 1) / 2) * width,
        y: ((1 - tmp.y) / 2) * height,
        reached: view.shown > 0.5,
      };
    });
    frameCb?.();

    if (moving) frame = requestAnimationFrame(render);
  };

  const invalidate = () => {
    if (!frame && !disposed) frame = requestAnimationFrame(render);
  };

  // The scene draws only on change, so a lost GPU context or a browser that drops
  // an offscreen canvas buffer would otherwise leave it blank for good. three's
  // renderer already calls preventDefault on context loss; redraw on restore and
  // whenever the canvas comes back into view.
  const onContextRestored = () => invalidate();
  canvas.addEventListener("webglcontextrestored", onContextRestored);
  const visibility =
    typeof IntersectionObserver === "undefined"
      ? null
      : new IntersectionObserver((entries) => {
          if (entries.some((entry) => entry.isIntersecting)) invalidate();
        });
  visibility?.observe(canvas);

  return {
    setDraw(next) {
      draw = Math.min(Math.max(next, 0), 1);
      invalidate();
    },
    setPointer(x, y) {
      pointer.set(x, y);
      invalidate();
    },
    resize(w, h) {
      width = Math.max(w, 1);
      height = Math.max(h, 1);
      renderer.setSize(width, height, false);
      camera.aspect = width / height;
      invalidate();
    },
    projected: () => projectedCache,
    onFrame(cb) {
      frameCb = cb;
    },
    dispose() {
      disposed = true;
      if (frame) cancelAnimationFrame(frame);
      canvas.removeEventListener("webglcontextrestored", onContextRestored);
      visibility?.disconnect();
      disposables.forEach((d) => d.dispose());
      renderer.dispose();
    },
  };
}
