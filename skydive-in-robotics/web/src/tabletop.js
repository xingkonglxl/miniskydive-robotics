/* Shared visual/contact geometry. Layout and dimensions are millimetres;
 * each rigid body is placed by its bottom centre. */
(function () {
  'use strict';
  const T = window.THREE,
    { PI, cos, sin } = Math;
  const mm = (...a) => a.map((n) => n / 1000);
  const food = {
    apple: [56, 56, 54, 0.085],
    pear: [48, 48, 66, 0.09],
    orange: [58, 58, 56, 0.085],
    tomato: [60, 60, 52, 0.09],
    pumpkin: [68, 68, 48, 0.12],
    lemon: [54, 44, 44, 0.075],
    banana: [90, 28, 30, 0.09, 'block'],
    avocado: [46, 54, 64, 0.09],
    carrot: [34, 34, 72, 0.075],
    broccoli: [68, 62, 70, 0.13, 'stem'],
    mushroom: [58, 58, 50, 0.075],
    strawberry: [42, 42, 48, 0.05],
    grapes: [44, 40, 62, 0.11],
    pineapple: [48, 48, 74, 0.22],
    carton: [48, 48, 98, 0.12, 'block'],
    'soda-can': [48, 48, 74, 0.16],
    'bottle-ketchup': [50, 50, 92, 0.2],
    honey: [60, 60, 54, 0.17],
    'shaker-salt': [34, 34, 66, 0.09],
    'pepper-mill': [36, 36, 74, 0.11],
    muffin: [60, 56, 50, 0.08],
    croissant: [84, 54, 34, 0.076, 'block'],
    burger: [68, 68, 54, 0.12],
    sandwich: [78, 58, 32, 0.11, 'block'],
    'rice-ball': [52, 64, 50, 0.11, 'block'],
    'maki-salmon': [50, 44, 36, 0.065],
    egg: [38, 44, 48, 0.052],
    cookie: [58, 52, 18, 0.036],
  };

  // Round the corners while preserving the box faces and outer dimensions.
  function roundedBox(w, d, h, r) {
    const geom = new T.BoxGeometry(w, d, h, 8, 8, 8);
    const { position, normal } = geom.attributes;
    const v = new T.Vector3(),
      p = new T.Vector3();
    const limit = new T.Vector3(w / 2 - r, d / 2 - r, h / 2 - r);
    const min = limit.clone().negate();
    for (let i = 0; i < position.count; ++i) {
      v.fromBufferAttribute(position, i);
      // Place four segments per edge bevel and one large flat face in the middle.
      for (const axis of ['x', 'y', 'z']) {
        const s = Math.sign(v[axis]);
        if (s)
          v[axis] = s * (limit[axis] + (r * ((4 * Math.abs(v[axis])) / (limit[axis] + r) - 1)) / 3);
      }
      p.copy(v).clamp(min, limit);
      v.sub(p).normalize();
      normal.setXYZ(i, v.x, v.y, v.z);
      p.addScaledVector(v, r);
      position.setXYZ(i, p.x, p.y, p.z);
    }
    return geom;
  }

  function dispose(root) {
    root.removeFromParent();
    const materials = new Set();
    root.traverse((o) => {
      o.geometry?.dispose();
      if (o.material) materials.add(o.material);
    });
    materials.forEach((m) => m.dispose());
  }

  function makeProp(node, name) {
    const shapes = [];
    const body = (mass, friction = 0.72) => ({ mass, friction, shapes });
    const draw = (geometry, color, x, y, z) => {
      const m = new T.Mesh(geometry, new T.MeshStandardMaterial({ color, roughness: 0.49 }));
      m.position.set(...mm(x, y, z));
      m.castShadow = m.receiveShadow = true;
      node.add(m);
      return m;
    };
    // z is the bottom of each component. Surface stripes carry no mass.
    function box(color, w, d, h, x = 0, y = 0, z = 0, weight = 1) {
      const pos = mm(x, y, z + h / 2),
        size = mm(w, d, h);
      const geo = roundedBox(...size, Math.min(0.003, ...size.map((s) => s * 0.4)));
      draw(geo, color, x, y, z + h / 2);
      if (weight > 0) shapes.push({ type: 'box', pos, size, weight });
    }
    function drum(color, r, h, z = 0, weight = 1) {
      const size = mm(r, h),
        pos = mm(0, 0, z + h / 2);
      draw(
        new T.CylinderGeometry(size[0], size[0], size[1], 40),
        color,
        0,
        0,
        z + h / 2,
      ).rotation.x = PI / 2;
      if (weight > 0) shapes.push({ type: 'cylinder', pos, size, weight });
    }
    // A single convex mesh would seal the hole. Use a ring of convex wedges.
    function ring(color, inner, outer, z, h, ox = 0, oy = 0) {
      const profile = [
        [inner, 0],
        [outer, 0],
        [outer, h],
        [inner, h],
        [inner, 0],
      ];
      const points = profile.map(([r, v]) => new T.Vector2(...mm(r, v)));
      draw(new T.LatheGeometry(points, 48), color, ox, oy, z).rotation.x = PI / 2;
      const segment = (angle) =>
        profile.slice(0, 4).map(([r, v]) => mm(ox + r * cos(angle), oy + r * sin(angle), z + v));
      for (let i = 0; i < 16; i++) {
        const vertices = [...segment((i * PI) / 8), ...segment(((i + 1) * PI) / 8)];
        shapes.push({ type: 'hull', vertices, weight: 1 / 16 });
      }
    }
    if (Object.hasOwn(food, name)) {
      const [w, d, h, mass, kind] = food[name];
      node.add(window.foodMesh(name, ...mm(w, d, h)));
      // The detailed mesh is visual. Use flat bases and a simplified grip surface.
      if (kind === 'block') {
        shapes.push({ type: 'box', pos: mm(0, 0, h / 2), size: mm(w * 0.9, d * 0.91, h) });
      } else {
        const r = Math.min(w, d) * 0.46;
        const cylinder = (radius, bottom, height) =>
          shapes.push({
            type: 'cylinder',
            pos: mm(0, 0, bottom + height / 2),
            size: mm(radius, height),
            weight: height,
          });
        if (kind === 'stem') {
          cylinder(0.54 * r, 0, 0.42 * h);
          cylinder(r, 0.42 * h, 0.58 * h);
        } else {
          cylinder(r, 0, 0.78 * h);
          cylinder(0.7 * r, 0.78 * h, 0.22 * h);
        }
      }
      return body(mass);
    }
    const colors = {
      blue: 0x3379d4,
      green: 0x22a16b,
      red: 0xe34c42,
      yellow: 0xf5b930,
      amber: 0xff9d25,
      gray: 0x8794a5,
    };
    // Printed targets are part of the tabletop, not movable pads.
    if (name.endsWith('Mark') || name === 'landing') {
      const wide = name === 'landing';
      const color = wide ? colors.green : colors[name.slice(0, -4)];
      const [w, d] = wide ? [510, 152] : [92, 92];
      for (const side of [-1, 1]) {
        draw(new T.PlaneGeometry(...mm(w, 5)), color, 0, (side * (d - 5)) / 2, 0.15).castShadow =
          false;
        draw(
          new T.PlaneGeometry(...mm(5, d - 10)),
          color,
          (side * (w - 5)) / 2,
          0,
          0.15,
        ).castShadow = false;
      }
      return null;
    }
    const wood = 0xc28b56,
      steel = 0xa0b1c2,
      ink = 0x2d4057,
      ivory = 0xfffcf2;
    if (Object.hasOwn(colors, name) || name === 'block') {
      const h = name === 'yellow' ? 44 : 50;
      box(colors[name] ?? colors.gray, 50, 50, h);
      box(ivory, 24, 4, 0.3, 0, 0, h, 0);
      return body(name === 'yellow' ? 0.075 : 0.082);
    }
    if (name.endsWith('Pad')) {
      drum(colors[name.slice(0, -3)], 45, 8);
      drum(ivory, 38, 0.3, 8, 0);
      drum(colors[name.slice(0, -3)], 35, 0.3, 8.3, 0);
      return body(0.14);
    }
    if (name === 'pin' || name.endsWith('Pin')) {
      const color = name === 'pin' ? wood : colors[name.slice(0, -3)];
      drum(color, 37, 10, 0, 4);
      drum(color, 9, 52, 10);
      return body(0.3);
    }
    function tray(color, w, d, h, bottom = 8) {
      box(color, w, d, bottom, 0, 0, 0, 7);
      for (const s of [-1, 1]) {
        box(color, w, 7, h - bottom, 0, (s * (d - 7)) / 2, bottom);
        box(color, 7, d - 14, h - bottom, (s * (w - 7)) / 2, 0, bottom);
      }
    }
    switch (name) {
      case 'dish':
        drum(ivory, 69, 6, 0, 4);
        ring(ivory, 59, 69, 6, 9);
        ring(0x6980aa, 64, 67, 15, 1);
        return body(0.25);
      case 'tray':
        tray(wood, 235, 130, 20);
        return body(0.34);
      case 'bento':
        tray(ink, 260, 145, 23);
        box(ink, 8, 131, 15, 0, 0, 8);
        for (const s of [-1, 1]) box(s < 0 ? 0xf0a64a : 0x5aa7dd, 110, 4, 0.3, s * 64, 0, 8, 0);
        return body(0.32);
      case 'basket':
        tray(colors.blue, 180, 164, 56);
        for (const s of [-1, 1]) box(0x89bcff, 180, 8, 6, 0, s * 78, 56);
        return body(0.36);
      case 'bin':
        tray(colors.green, 145, 140, 75);
        return body(0.38);
      case 'lid':
        box(colors.yellow, 155, 150, 12, 0, 0, 0, 5);
        drum(0xd27020, 19, 31, 12);
        return body(0.1);
      case 'board':
        box(wood, 180, 100, 12);
        for (let i = -3; i <= 3; i++) box(0xa87443, 170, 2, 0.3, 0, i * 12, 12, 0);
        return body(0.3);
      case 'podium':
      case 'highPodium': {
        const high = name === 'highPodium';
        const h = high ? 96 : 62;
        box(ink, 124, 124, 8);
        box(steel, 80, 80, h - 16, 0, 0, 8);
        box(ink, 132, 132, 8, 0, 0, h - 8);
        box(colors.amber, 112, 112, 0.3, 0, 0, h, 0);
        return body(high ? 0.62 : 0.5);
      }
      case 'step':
        box(0x567ca3, 110, 100, 30);
        return body(0.32);
      case 'eggCup':
        box(colors.amber, 124, 76, 8, 0, 0, 0, 6);
        for (const x of [-30, 30]) ring(colors.amber, 22, 30, 8, 18, x);
        return body(0.24);
      case 'socket':
        box(0x20252d, 116, 56, 12, 0, 0, 0, 7);
        for (const x of [-29, 29]) ring(0x20252d, 20, 27, 12, 42, x);
        return body(0.36);
      case 'battery':
        drum(0xe5ad39, 16, 70);
        drum(ink, 16, 8, 70);
        drum(steel, 8, 5, 78);
        return body(0.085);
      case 'washer':
        ring(steel, 15, 31, 0, 22);
        return body(0.065);
      case 'spoolR':
      case 'spoolB':
        ring(ink, 15, 33, 0, 7);
        ring(name === 'spoolR' ? colors.red : colors.blue, 15, 30, 7, 32);
        ring(ink, 15, 33, 39, 7);
        return body(0.1);
      case 'gear':
        ring(0xed843d, 16, 30, 0, 23);
        for (let i = 0; i < 8; i++) {
          const angle = (i * PI) / 4;
          box(0xffa147, 10, 10, 23, 31 * cos(angle), 31 * sin(angle), 0, 0.05);
        }
        return body(0.095);
      case 'hammer':
        box(wood, 116, 24, 24, -10);
        box(ink, 36, 26, 26, -56);
        box(steel, 40, 58, 40, 54, 0, 0, 2);
        return body(0.13);
      case 'bolt':
        drum(steel, 22, 16);
        drum(ink, 14, 42, 16);
        return body(0.1);
      case 'stove':
        box(ink, 340, 260, 22);
        for (const x of [-83, 83])
          draw(new T.CircleGeometry(0.066, 48), 0x505b67, x, 0, 22.15).castShadow = false;
        return body(0.62);
      case 'frame':
        for (const side of [-1, 1]) {
          box(ink, 38, 42, 68, side * 167);
          box(colors.blue, 82, 36, 26, side * 200, 0, 58);
        }
        box(colors.blue, 322, 36, 24, 0, 0, 60);
        return body(0.26);
      case 'gate':
        for (const s of [-1, 1]) box(colors.blue, 20, 48, 92, s * 57.5);
        box(0x548ccb, 135, 48, 20, 0, 0, 92);
        return body(0.18);
      case 'roof': {
        const profile = [
          [-77, 0],
          [77, 0],
          [77, 8],
          [15, 45],
          [-15, 45],
          [-77, 8],
        ];
        const outline = new T.Shape(profile.map(([x, z]) => new T.Vector2(...mm(x, z))));
        const geo = new T.ExtrudeGeometry(outline, { depth: 0.06, bevelEnabled: false });
        draw(geo, colors.red, 0, 30, 0).rotation.x = PI / 2;
        const vertices = [-30, 30].flatMap((y) => profile.map(([x, z]) => mm(x, y, z)));
        shapes.push({ type: 'hull', vertices });
        return body(0.13);
      }
      case 'beam':
        box(colors.green, 180, 32, 26);
        return body(0.13);
      case 'pillar':
        box(wood, 44, 44, 62);
        return body(0.12);
      case 'longTray':
        tray(0x258586, 325, 120, 26, 12);
        for (const s of [-1, 1]) {
          box(0x258586, 14, 34, 58, s * 162);
          box(ink, 80, 36, 26, s * 200, 0, 50);
        }
        return body(0.24);
      case 'plank':
        box(wood, 460, 44, 38);
        for (const s of [-1, 1]) box(ink, 54, 41, 0.4, s * 192, 0, 38, 0);
        return body(0.26);
      case 'pot':
        drum(0x1846ad, 82, 8);
        drum(0x1c55c9, 96, 102, 4, 20);
        ring(steel, 90, 99, 102, 6);
        for (const s of [-1, 1]) {
          box(0x1c55c9, 36, 38, 22, s * 108, 0, 92);
          box(ink, 20, 36, 22, s * 132, 0, 92);
        }
        return body(0.34);
      case 'cup':
      case 'glass': {
        const clear = name === 'glass',
          tint = clear ? 0xb8e1ef : 0xfffaf0;
        drum(tint, 34, 8, 0, 5);
        ring(tint, 29, 34, 8, 62);
        if (!clear) {
          box(colors.blue, 16, 14, 8, 35, 0, 48);
          box(colors.blue, 10, 14, 38, 44, 0, 18);
          box(colors.blue, 16, 14, 8, 35, 0, 18);
        }
        return body(clear ? 0.14 : 0.17);
      }
      case 'box':
      case 'nestTray': {
        const [w, d, h] = name === 'box' ? [122, 106, 60] : [98, 82, 38];
        tray(name === 'box' ? wood : ink, w, d, h);
        return body(0.34);
      }
      case 'toy':
        box(colors.blue, 54, 56, 27);
        box(0x8bd5ed, 32, 52, 18, -4, 0, 27, 0.4);
        for (const x of [-17, 17])
          for (const y of [-29, 29])
            draw(new T.CylinderGeometry(0.011, 0.011, 0.009, 24), ink, x, y, 11);
        return body(0.12);
      case 'tube':
        drum(0xaed9e8, 15, 78);
        drum(colors.red, 17, 13, 78);
        return body(0.052);
      case 'brush':
        box(colors.blue, 132, 25, 14, 0, 0, 10);
        box(0xe2c17e, 146, 34, 12, 0, 0, 0);
        return body(0.074);
      case 'book':
        box(colors.blue, 130, 96, 27);
        box(ivory, 130, 96.5, 20, 1, 0, 3, 0);
        return body(0.19);
      case 'ring':
        ring(0x3379d4, 15, 32, 0, 23);
        return body(0.11);
      case 'cone':
        box(colors.amber, 60, 60, 8);
        drum(colors.amber, 20, 64, 8);
        return body(0.11);
    }
    throw new RangeError('未知桌面物件：' + name);
  }

  function build(root, items, random = null) {
    if (!root || !Array.isArray(items)) throw new TypeError('桌面物件配置无效');
    const shift = random ? [random(-0.008, 0.008), random(-0.008, 0.008)] : [0, 0];
    const props = [];
    items.forEach(([name, x, y, z = 0, yaw = 0], i) => {
      const node = new T.Group();
      node.position.set(x / 1000 + shift[0], y / 1000 + shift[1], z / 1000);
      node.rotation.z = (yaw * PI) / 180;
      node.name = 'tabletop:' + name;
      root.add(node);
      const spec = makeProp(node, name);
      if (spec)
        props.push({
          id: 'item_' + i,
          node,
          pos: node.position.toArray(),
          quat: node.quaternion.toArray(),
          ...spec,
        });
    });
    return props;
  }

  window.Tabletop = Object.freeze({ build, dispose, roundedBox });
})();
