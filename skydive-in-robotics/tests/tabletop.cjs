'use strict';
// Permanent headless regression for the catalog-driven tabletop scenes.
const assert = require('node:assert/strict');
const { pathToFileURL } = require('node:url');

global.window = global;
global.document = { baseURI: pathToFileURL(require.resolve('../web/vendor/mujoco.js')).href };

const T = (global.THREE = require('../web/vendor/three.min.js'));
require('../web/src/kinematics.js');
require('../web/src/robot-shapes.js');
require('../web/src/catalog.js');
require('../web/assets/food.js');
require('../web/src/tabletop.js');
require('../web/vendor/mujoco.js');
require('../web/src/physics.js');
require('../web/dual/physics.js');
require('../web/dual/tasks.js');

const DRIFT_LIMIT = 0.001;
const UPRIGHT_DOT = 0.999;
const DUAL_SEEDS = [0, 42];
const DUAL_BASES = {
  left: { pos: [-0.648, 0, 0], yaw: 0 },
  right: { pos: [0.648, 0, 0], yaw: Math.PI },
};
const DUAL_TABLE = [1.68, 1];
const TABLE_BOUNDS = {
  single: { x: [-0.255, 1.125], y: [-0.52, 0.52] },
  dual: { x: [-0.84, 0.84], y: [-0.5, 0.5] },
};
const COMMON_FIELDS = ['id', 'title', 'ref', 'instruction'];
const ALLOWED_FIELDS = new Set([...COMMON_FIELDS, 'start', 'goal', 'items', 'hold']);
const SHAPE_TYPES = new Set(['box', 'cylinder', 'hull', 'capsule', 'sphere']);

const finite = (value) => typeof value === 'number' && Number.isFinite(value);
const finiteArray = (value, length) =>
  Array.isArray(value) && (length === undefined || value.length === length) && value.every(finite);
const markName = (name) => name.endsWith('Mark') || name === 'landing';
const labelFor = (mode, task, seed) =>
  `${mode} ${task.id}${seed === undefined ? '' : ` seed=${seed}`}`;

function assertText(value, where) {
  assert(
    typeof value === 'string' && value.length > 0 && value.trim() === value,
    `${where}: expected a non-empty trimmed string, got ${JSON.stringify(value)}`,
  );
}

function validateTask(mode, task) {
  assert(task && typeof task === 'object' && !Array.isArray(task), `${mode}: invalid task object`);
  const where = labelFor(mode, task);
  for (const key of Object.keys(task))
    assert(ALLOWED_FIELDS.has(key), `${where}: unknown field ${key}`);
  for (const key of COMMON_FIELDS) assertText(task[key], `${where}.${key}`);
  assert(/^[a-z][a-z0-9_]*$/.test(task.id), `${where}: invalid id`);
  if (Object.hasOwn(task, 'hold'))
    assert.equal(typeof task.hold, 'boolean', `${where}.hold must be boolean`);

  const driven = Object.hasOwn(task, 'items');
  if (driven) {
    assert(Array.isArray(task.items) && task.items.length > 0, `${where}.items must be non-empty`);
    assert(!Object.hasOwn(task, 'start') && !Object.hasOwn(task, 'goal'), `${where}: mixed fields`);
  } else if (mode === 'single') {
    assert(finiteArray(task.start, 3) && finiteArray(task.goal, 3), `${where}: start/goal invalid`);
  } else {
    assert(
      !Object.hasOwn(task, 'start') && !Object.hasOwn(task, 'goal'),
      `${where}: invalid fields`,
    );
  }

  if (!driven) return;
  const bounds = TABLE_BOUNDS[mode];
  for (const [index, item] of task.items.entries()) {
    const at = `${where}.items[${index}]`;
    assert(
      Array.isArray(item) && item.length >= 3 && item.length <= 5,
      `${at}: expected [name, x, y, z?, yaw?]`,
    );
    const [name, x, y, z = 0, yaw = 0] = item;
    assertText(name, `${at}[0]`);
    for (const [axis, value] of [
      ['z', z],
      ['yaw', yaw],
    ])
      assert(finite(value), `${at}.${axis}`);
    assert(
      finite(x) && x >= bounds.x[0] * 1000 && x <= bounds.x[1] * 1000,
      `${at}: x out of table`,
    );
    assert(
      finite(y) && y >= bounds.y[0] * 1000 && y <= bounds.y[1] * 1000,
      `${at}: y out of table`,
    );
    assert(z >= 0 && z <= 300, `${at}: z out of range`);
    assert(Math.abs(yaw) <= 360, `${at}: yaw out of range`);
  }
}

// Exercise both production loading paths: the single-arm page builds catalog
// items directly, while the dual-arm page delegates them to DualTasks.create.
function loadSingle(task) {
  const scene = new T.Scene(),
    root = new T.Group();
  scene.add(root);
  const props = Tabletop.build(root, task.items);
  return { scene, root, props, dispose: () => Tabletop.dispose(root) };
}

function loadDual(task, seed) {
  const scene = new T.Scene();
  const loaded = DualTasks.create(scene, task.id, seed);
  assert.equal(scene.children.length, 1, `dual ${task.id}: expected one scene root`);
  return { scene, root: scene.children[0], ...loaded };
}

function assertInsideTable(root, mode, where) {
  const limits = TABLE_BOUNDS[mode];
  for (const [index, node] of root.children.entries()) {
    const box = new T.Box3().setFromObject(node);
    const values = [...box.min.toArray(), ...box.max.toArray()];
    assert(values.every(finite), `${where} node ${index}: non-finite bounds`);
    assert(
      box.min.x >= limits.x[0] - 1e-6 &&
        box.max.x <= limits.x[1] + 1e-6 &&
        box.min.y >= limits.y[0] - 1e-6 &&
        box.max.y <= limits.y[1] + 1e-6,
      `${where} node ${node.name || index}: footprint leaves table`,
    );
  }
}

function validateShapes(prop, where) {
  assert(prop.shapes.length > 0, `${where}: rigid body has no collision shapes`);
  for (const [index, shape] of prop.shapes.entries()) {
    const at = `${where} shape ${index}`;
    assert(shape && SHAPE_TYPES.has(shape.type), `${at}: invalid shape type ${shape?.type}`);
    const w = shape.weight ?? 1;
    assert(finite(w) && w > 0, `${at}: invalid weight`);
    for (const key of ['pos', 'size', 'euler', 'fromto'])
      if (Object.hasOwn(shape, key))
        assert(finiteArray(shape[key]), `${at}.${key} must contain finite numbers`);
    if (shape.type === 'hull') {
      const vertices = Array.isArray(shape.vertices) ? shape.vertices.flat() : null;
      assert(
        finiteArray(vertices) && vertices.length >= 12 && vertices.length % 3 === 0,
        `${at}: invalid hull vertices`,
      );
    } else {
      assert(
        finiteArray(shape.size) && shape.size.every((value) => value > 0),
        `${at}: invalid size`,
      );
    }
  }
}

function validateBodies(mode, task, loaded, seed) {
  const where = labelFor(mode, task, seed);
  assertInsideTable(loaded.root, mode, where);

  assert.equal(loaded.root.children.length, task.items.length, `${where}: item node count`);
  const expected = [];
  for (const [index, [name]] of task.items.entries()) {
    const node = loaded.root.children[index];
    const at = `${where} item ${index} (${name})`;
    assert.equal(node.name, `tabletop:${name}`, `${at}: node name`);
    if (markName(name)) {
      assert(node.children.length > 0, `${at}: mark has no visual geometry`);
      assert(
        !loaded.props.some(({ id, node: body }) => id === `item_${index}` || body === node),
        `${at}: mark became rigid`,
      );
    } else {
      expected.push(`item_${index}`);
    }
  }
  assert.deepEqual(
    loaded.props.map(({ id }) => id),
    expected,
    `${where}: rigid/item mapping`,
  );

  for (const [index, prop] of loaded.props.entries()) {
    const at = `${where} node ${index} (${prop.node.name || prop.id})`;
    assert(finiteArray(prop.pos, 3) && finiteArray(prop.quat, 4), `${at}: non-finite spawn pose`);
    assert(finite(prop.mass) && prop.mass > 0, `${at}: invalid mass`);
    assert(finite(prop.friction) && prop.friction > 0, `${at}: invalid friction`);
    assert(Math.abs(Math.hypot(...prop.quat) - 1) < 1e-6, `${at}: non-unit spawn quaternion`);
    assert(finiteArray(prop.node.position.toArray(), 3), `${at}: non-finite node position`);
    assert(finiteArray(prop.node.quaternion.toArray(), 4), `${at}: non-finite node quaternion`);
    validateShapes(prop, at);
  }
}

function assertPoses(props, where, stage) {
  for (const [index, prop] of props.entries()) {
    const { node } = prop;
    const at = `${where} node ${index} (${node.name || prop.id}) after ${stage}`;
    assert(finiteArray(node.position.toArray(), 3), `${at}: non-finite position`);
    assert(finiteArray(node.quaternion.toArray(), 4), `${at}: non-finite quaternion`);
    assert(Math.abs(node.quaternion.length() - 1) < 1e-5, `${at}: non-unit quaternion`);
    const up = new T.Vector3(0, 0, 1).applyQuaternion(node.quaternion).z;
    assert(up >= UPRIGHT_DOT, `${at}: not upright (up.z=${up})`);
  }
}

function checkDrift(props, expected, where, stage) {
  let worst = 0;
  for (const [index, prop] of props.entries()) {
    const { node } = prop;
    const drift = node.position.distanceTo(expected[index]);
    worst = Math.max(worst, drift);
    const at = `${where} node ${index} (${node.name || prop.id}) after ${stage}`;
    assert(drift < DRIFT_LIMIT, `${at}: drift ${(drift * 1000).toFixed(3)} mm >= 1 mm`);
  }
  return worst;
}

function assertPhysicsState(sim, mode, where, stage) {
  const readings = mode === 'single' ? [sim.read()] : [sim.read('left'), sim.read('right')];
  for (const reading of readings) {
    const values = [...reading.joints, reading.left, reading.right, reading.width];
    assert(values.every(finite), `${where}: non-finite physics state after ${stage}`);
  }
}

function checkPhysics(mj, mode, task, loaded, seed) {
  const where = labelFor(mode, task, seed);
  const sim =
    mode === 'single'
      ? buildPhysics(mj, loaded.props)
      : buildDualPhysics(mj, { bases: DUAL_BASES, table: DUAL_TABLE, props: loaded.props });
  try {
    const spawn = loaded.props.map(({ node }) => node.position.clone());
    sim.paint();
    const settled = loaded.props.map(({ node }) => node.position.clone());
    assertPhysicsState(sim, mode, where, 'reset');
    assertPoses(loaded.props, where, 'reset');

    sim.advance(Math.round(2 / sim.dt));
    sim.paint();
    assertPhysicsState(sim, mode, where, '2 s idle');
    assertPoses(loaded.props, where, '2 s idle');
    const drift = Math.max(
      checkDrift(loaded.props, spawn, where, '2 s idle vs spawn'),
      checkDrift(loaded.props, settled, where, '2 s idle vs settled'),
    );

    const counts = [loaded.scene.children.length, loaded.root.children.length];
    sim.reset();
    sim.paint();
    assert.deepEqual(
      [loaded.scene.children.length, loaded.root.children.length],
      counts,
      `${where}: reset changed scene structure`,
    );
    assertPhysicsState(sim, mode, where, 'second reset');
    assertPoses(loaded.props, where, 'second reset');
    checkDrift(loaded.props, spawn, where, 'reset');
    return { bodies: loaded.props.length, drift };
  } finally {
    sim.dispose();
  }
}

function checkScenario(mj, mode, task, seed) {
  const where = labelFor(mode, task, seed);
  let loaded;
  let result;
  try {
    loaded = mode === 'single' ? loadSingle(task) : loadDual(task, seed);
    validateBodies(mode, task, loaded, seed);
    result = checkPhysics(mj, mode, task, loaded, seed);
  } catch (error) {
    if (!String(error.message).startsWith(where)) error.message = `${where}: ${error.message}`;
    throw error;
  } finally {
    loaded?.dispose();
  }
  checkDisposed(loaded, where);
  return result;
}

function checkDisposed(loaded, where) {
  assert.equal(loaded.root.parent, null, `${where}: disposed root still has a parent`);
  assert.equal(loaded.scene.children.length, 0, `${where}: scene residue remains after dispose`);
}

async function main() {
  assert.deepEqual(Object.keys(RobotScenes).sort(), ['dual', 'single']);
  assert.equal(RobotScenes.single.length, 50, 'single catalog must contain 50 tasks');
  assert.equal(RobotScenes.dual.length, 60, 'dual catalog must contain 60 tasks');
  for (const [mode, tasks] of Object.entries(RobotScenes)) {
    assert(Array.isArray(tasks), `${mode} catalog must be an array`);
    for (const task of tasks) validateTask(mode, task);
  }
  const allIds = Object.values(RobotScenes)
    .flat()
    .map(({ id }) => id);
  assert.equal(new Set(allIds).size, allIds.length, 'catalog ids must be unique');
  assert.equal(
    RobotScenes.dual.filter(task => task.ref === '非对称协作').length,
    10,
    'dual catalog must contain 10 asymmetric collaboration tasks',
  );

  const mj = await loadPhysicsEngine();
  const stats = { layouts: 0, bodies: 0, maxDrift: 0, marks: 0, landings: 0 };
  for (const [mode, tasks] of Object.entries(RobotScenes)) {
    for (const task of tasks.filter(({ items }) => items)) {
      for (const seed of mode === 'single' ? [undefined] : DUAL_SEEDS) {
        const result = checkScenario(mj, mode, task, seed);
        stats.layouts++;
        stats.bodies += result.bodies;
        stats.maxDrift = Math.max(stats.maxDrift, result.drift);
        for (const [name] of task.items) {
          if (name === 'landing') stats.landings++;
          else if (markName(name)) stats.marks++;
        }
      }
    }
  }
  assert(stats.marks > 0, 'catalog must exercise colored mark targets');
  assert(stats.landings > 0, 'catalog must exercise landing targets');
  console.log(
    `PASS 50+60 catalog, ${stats.layouts} layouts / ${stats.bodies} rigid bodies, ` +
      `${stats.marks} marks + ${stats.landings} landings, max drift ` +
      `${(stats.maxDrift * 1000).toFixed(3)} mm`,
  );
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
