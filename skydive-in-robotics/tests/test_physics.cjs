'use strict';
// Independent headless test bench. This file is never loaded by the page.
// All trial commands are fixed in advance. Only the assertions query body poses.
const assert = require('node:assert/strict');
const { pathToFileURL } = require('node:url');
global.window = global;
global.document = { baseURI: pathToFileURL(require.resolve('../web/vendor/mujoco.js')).href };
const T = (global.THREE = require('../web/vendor/three.min.js'));
const K = require('../web/src/kinematics.js');
require('../web/vendor/mujoco.js');
require('../web/src/robot-shapes.js');
require('../web/src/catalog.js');
require('../web/assets/panda-assets.js');
require('../web/src/kitchen.js');
require('../web/src/props.js');
require('../web/src/instruction.js');
require('../web/src/simulation.js');
require('../web/src/physics.js');

// Obtain the same hollow ceramic collision meshes as the renderer without GL.
const bowlParts = [];
const group = (parent, ...xyz) => {
  const g = new T.Group();
  if (xyz.length) g.position.set(...xyz);
  parent.add(g);
  return g;
};
const blank = () => new T.Group();
buildKitchen(
  {
    T,
    scene: new T.Scene(),
    group,
    box: blank,
    cylinder: blank,
    ceramic: blank,
    torus: blank,
    surface: blank,
    cookies: group,
    rigid: (node, id, mass, shapes, friction) => {
      if (id === 'bowl' || id === 'spare') bowlParts.push({ node, mass, shapes, friction });
    },
  },
  { id: 'bench', start: [0, 0, 0], goal: [0, 0, 0] },
);
assert.equal(bowlParts.length, 2);
assert.deepEqual(bowlParts[0].shapes, bowlParts[1].shapes);
assert.equal(bowlParts[0].mass, bowlParts[1].mass);
assert.equal(bowlParts[0].friction, bowlParts[1].friction);
// Assign unrelated names and locations, with no task ID in the engine.
const props = bowlParts.map((p, i) => ({
  ...p,
  id: 'vessel_' + i,
  quat: [0, 0, 0, 1],
  pos: [0.44, i ? 0.15 : -0.15, 0],
}));
// Replace only the renderer and frame clock. Keep the real scene selection,
// object transforms, table checks, IK, gripper contacts and dynamics.
function tabletop(mj) {
  let bodies = [],
    tick;
  global.requestAnimationFrame = (callback) => {
    tick = callback;
  };
  const noop = () => {};
  global.SkyViewport = () => ({
    objects: () => bodies,
    changeScene(config) {
      bodies = [];
      buildTaskProps({
        T,
        scene: new T.Scene(),
        group,
        box: blank,
        mesh: blank,
        cylinder: blank,
        torus: blank,
        ceramic: blank,
        surface: blank,
        paint: blank,
        label: () => new T.Mesh(),
        rigid(node, id, mass, shapes, friction = 0.65) {
          const pos = node.getWorldPosition(new T.Vector3()).toArray();
          const quat = node.getWorldQuaternion(new T.Quaternion()).toArray();
          bodies.push({ id, node, mass, shapes, friction, pos, quat });
        },
      }, config);
    },
    resetView: noop,
    commitScene: noop,
    update: noop,
    draw: noop,
  });
  const { api } = createSimulation(mj, noop);
  const moveTo = (x, y, z) => {
    const tcp = api.getState().tcp.positionMm;
    const delta = [x, y, z].map((v, i) => v - tcp[i]);
    const measured = api.moveEE([...delta, 0, 0, 0]).tcp.positionMm;
    assert(Math.hypot(measured[0] - x, measured[1] - y, measured[2] - z) < 0.5);
  };
  const body = (key) => bodies.find(({ id }) => id === key).node;
  const upright = (node) => new T.Vector3(0, 0, 1).applyQuaternion(node.quaternion).z > 0.999;
  for (const [id, item, target, height, pickup, drop] of [
    ['stack', 'block', 'base_block', 0.072, [425, 60, 29], [520, -138, 106]],
    ['serve', 'can', 'coaster', 0.008, [445, -65, 83], [408, 149, 88]],
  ]) {
    assert.equal(api.selectScene(id).sceneId, id);
    const object = body(item),
      support = body(target),
      start = object.position.clone();
    moveTo(pickup[0], pickup[1], 185);
    moveTo(...pickup);
    api.setGripper(0);
    moveTo(pickup[0], pickup[1], 185);
    assert(object.position.z - start.z > 0.09, id + ' failed to lift');
    const held = api.getState();
    const custom = `保持夹持，将${item}放到目标位置`;
    const updated = api.setInstruction(`  ${custom}  `);
    assert.equal(updated.instruction, custom);
    assert.equal(updated.sceneId, id);
    assert.deepEqual(updated.jointsDeg, held.jointsDeg);
    assert.deepEqual(updated.tcp, held.tcp);
    assert.equal(updated.gripperMm, held.gripperMm);
    moveTo(drop[0], drop[1], 185);
    moveTo(...drop);
    api.setGripper(80);
    moveTo(drop[0], drop[1], 187);
    const end = object.position.clone();
    const now = performance.now();
    for (let i = 1; i <= 10; i++) tick(now + 100 * i);
    const offset = object.position.clone().sub(support.position);
    assert(api.getState().gripperMm > 79 && upright(object) && upright(support));
    assert(Math.hypot(offset.x, offset.y) < 0.008 && Math.abs(offset.z - height) < 0.001);
    assert(object.position.distanceTo(end) < 0.001, id + ' slipped after release');
    assert.equal(api.reset().instruction, custom);
    assert(object.position.distanceTo(start) < 0.001, id + ' failed to reset');
    console.log(id, '提起、更新目标不中断、落点、直立稳定、松爪与重置通过');
  }
}

const pad = robotShapes.finger.find((g) => g.pad);
const rubber = pad.friction;
(async () => {
  const mj = await loadPhysicsEngine();
  console.log('MuJoCo', mj.mj_versionString());
  tabletop(mj);
  for (const slick of [false, true]) {
    pad.friction = slick ? [0.0001, 0.00001, 0.00001] : rubber;
    const sim = buildPhysics(mj, props);
    const go = (x, y, z) => {
      const current = sim.read().joints;
      const initial = K.fk(current).tcp.p;
      const delta = [x, y, z].map((v, i) => (v - initial[i]) * 1000);
      sim.drive(K.solveIncrement(current, delta.concat(0, 0, 0)));
    };
    try {
      for (const [i, y] of [
        [0, -0.15],
        [1, 0.15],
      ]) {
        for (const dx of [0, 0.064]) {
          sim.reset();
          go(0.44 + dx, y, 0.19);
          go(0.44 + dx, y, 0.032);
          sim.drive(null, 0);
          go(0.44 + dx, y, 0.15);
          sim.advance(500);
          sim.paint();
          const height = props[i].node.position.z * 1000;
          const width = sim.read().width;
          assert(
            props[1 - i].node.position.distanceTo(new T.Vector3(...props[1 - i].pos)) < 0.0002,
          );
          if (!slick && dx === 0) assert(height > 100 && width > 65);
          else assert(Math.abs(height) < 1 && width < 1);
          sim.drive(null, 80);
          sim.advance(500);
          sim.paint();
          assert(Math.abs(props[i].node.position.z) < 0.001);
          console.log(
            slick ? '低摩擦' : '正常摩擦',
            '编号',
            i,
            dx ? '夹空' : '对中',
            '提起高度',
            height.toFixed(2),
            'mm，释放后落回桌面',
          );
        }
      }
    } finally {
      sim.dispose();
      pad.friction = rubber;
    }
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
