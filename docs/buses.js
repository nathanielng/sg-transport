// The animated 3D buses on the landing page, drawn with Three.js.
// If Three.js or WebGL is unavailable, the SVG buses in the page stay as they are.
// The liveries are only loosely inspired by Singapore buses: no logos or operator names.
(async () => {
  const road = document.querySelector(".road");
  const { busAt, LOOP } = globalThis.demoSchedule;
  let THREE, renderer;
  try {
    THREE = await import("https://cdn.jsdelivr.net/npm/three@0.170.0/build/three.module.min.js");
    renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  } catch (e) {
    return;
  }

  const PX_PER_METRE = 15;
  const HEIGHT_PX = 150;
  const STOP_X = -0.5;     // where the front of a bus halts, in metres from the middle of the street
  // Proportions measured from photographs: length by number of decks.
  const LENGTH = { 1: 13.4, 2: 13.8 };
  const WIDTH = 2.55;
  const WHEEL = 0.49;

  const LIVERIES = {
    coral:  { top: "#e8603c", mid: "#f4f4f2", low: "#7a3585" },
    yellow: { top: "#f0b62f", mid: "#fbf3da", low: "#8c5a16" },
    green:  { top: "#58ad4f", mid: "#e9f5e4", low: "#25653a" },
  };
  // Made-up service numbers for the demo stop. The last value is how full the bus is:
  // true = standing room only (LTA's arrival data reports this for real buses).
  const FLEET = [
    ["coral", 2, "07", true], ["yellow", 1, "015", false], ["green", 2, "042", false], ["coral", 1, "03", true],
    ["yellow", 2, "088", false], ["green", 1, "021", false], ["coral", 2, "054", true], ["yellow", 1, "08", false],
  ];
  const STOP_CODE = "00000";

  const flat = (color) => new THREE.MeshLambertMaterial({ color });
  const dark = flat("#17191d");
  const rimMaterial = flat("#c4c9d1");

  // Paint a face of the bus on a canvas. Coordinates are metres, with y measured up from the road.
  function painted(width, bottom, top, paint) {
    const scale = 110;
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(width * scale);
    canvas.height = Math.round((top - bottom) * scale);
    const g = canvas.getContext("2d");
    g.setTransform(scale, 0, 0, -scale, 0, top * scale);
    paint(g);
    const texture = new THREE.CanvasTexture(canvas);
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.anisotropy = 8;
    const mesh = new THREE.Mesh(
      new THREE.PlaneGeometry(width, top - bottom),
      new THREE.MeshLambertMaterial({ map: texture, transparent: true }));
    mesh.position.y = (top + bottom) / 2;
    return mesh;
  }

  function box(g, x, y, w, h, r, fill) {
    g.fillStyle = fill;
    g.beginPath();
    g.roundRect(x, y, w, h, r);
    g.fill();
  }

  function polygon(g, fill, points) {
    g.fillStyle = fill;
    g.beginPath();
    points.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y)));
    g.fill();
  }

  function glass(g, x, y, w, h, r = 0.1) {
    const shade = g.createLinearGradient(0, y + h, 0, y);
    shade.addColorStop(0, "#5d7488");
    shade.addColorStop(0.4, "#263545");
    shade.addColorStop(1, "#121b25");
    box(g, x, y, w, h, r, shade);
  }

  function lettering(g, text, x, y, size) {
    g.save();
    g.translate(x, y);
    g.scale(1, -1);
    g.fillStyle = "#ffa629";
    g.font = `700 ${size}px ui-monospace, Menlo, monospace`;
    g.textAlign = "center";
    g.textBaseline = "middle";
    g.fillText(text, 0, 0);
    g.restore();
  }

  // The side with the doors. x runs from the front (0) to the back.
  function passenger(g, cx, y, h, n, tall) {
    const height = tall ? h * 0.66 : h * 0.42;
    box(g, cx - 0.17, y - 0.05, 0.34, height, 0.13, ["#5b8fb9", "#c9ced6", "#7aa874", "#8d6aa8", "#d08770"][n % 5]);
    g.fillStyle = ["#c89a7c", "#a9755a", "#e0b79a"][n % 3];
    g.beginPath();
    g.arc(cx, y + height + 0.07, 0.125, 0, Math.PI * 2);
    g.fill();
  }

  // Seats and passengers, seen through one window. A full bus has every seat taken, and people
  // standing where that is allowed (not on the upper deck); otherwise only a few are on board.
  function cabin(g, x, y, w, h, n, full, aisle) {
    g.save();
    g.beginPath();
    g.rect(x, y, w, h);
    g.clip();
    for (const at of [0.12, 0.58]) box(g, x + w * at, y - 0.05, w * 0.24, h * 0.38, 0.07, "#a4503f");
    if (full) {
      passenger(g, x + w * 0.3, y, h, n, false);
      passenger(g, x + w * 0.75, y, h, n + 2, false);
      if (aisle) {
        g.fillStyle = "#e8b923";               // grab rail, with people holding on
        g.fillRect(x, y + h * 0.9, w, 0.035);
        passenger(g, x + w * 0.52, y, h, n + 3, true);
        if (n % 2) passenger(g, x + w * 0.1, y, h, n + 1, true);
      }
    } else if (n % 4 === 0) {
      passenger(g, x + w * (n % 8 ? 0.3 : 0.74), y, h, n, false);
    }
    g.fillStyle = "rgba(255,255,255,.13)";      // reflection across the pane
    g.beginPath();
    g.moveTo(x + w * 0.15, y);
    g.lineTo(x + w * 0.38, y);
    g.lineTo(x + w * 0.72, y + h);
    g.lineTo(x + w * 0.49, y + h);
    g.fill();
    g.restore();
  }

  function side(livery, decks, axles, route, full) {
    const top = decks === 2 ? 4.4 : 3.05;
    const L = LENGTH[decks];
    return painted(L - 0.5, 0.35, top - 0.05, (g) => {
      g.translate(-0.25, 0);
      box(g, 0, 0.35, L, top - 0.4, 0.1, livery.mid);
      // diagonal sweeps: roof colour towards the back, skirt colour rising behind
      if (decks === 2) polygon(g, livery.top, [[7.4, 2.55], [10.6, 4.4], [L, 4.4], [L, 2.1], [L - 0.7, 2.55]]);
      else polygon(g, livery.top, [[L - 3.6, 1.2], [L - 2.9, 1.42], [L, 1.42], [L, 1.2]]);
      polygon(g, livery.low, [[4.2, 0.35], [9.4, 1.42], [L, 1.42], [L, 0.35]]);
      box(g, 0, 0.35, L, 0.22, 0, livery.low);
      g.fillStyle = livery.top;
      g.fillRect(0, top - 0.24, L, 0.19);

      const windows = (y, h, from, count, aisle = true) => {
        box(g, from, y - 0.05, L - 0.35 - from, h + 0.1, 0.14, "#0c0f13");
        const step = (L - 0.45 - from) / count;
        for (let i = 0; i < count; i++) {
          glass(g, from + 0.05 + i * step, y, step - 0.07, h);
          cabin(g, from + 0.05 + i * step, y, step - 0.07, h, i + Math.round(y * 2) + route.length, full, aisle);
          g.fillStyle = "#3a4755";            // opening vent along the top of each pane
          g.fillRect(from + 0.05 + i * step, y + h * 0.76, step - 0.07, 0.03);
        }
      };
      if (decks === 2) {
        windows(3.18, 0.9, 0.3, 8, false);
        windows(1.5, 1.0, 1.9, 7);
      } else {
        windows(1.4, 1.34, 1.9, 8);
      }

      const doorTop = decks === 2 ? 2.55 : 2.62;
      for (const [x, w] of decks === 2 ? [[0.3, 1.3], [6.0, 1.3]] : [[0.25, 1.5], [6.9, 1.55]]) {
        box(g, x, 0.42, w, doorTop - 0.42, 0.08, "#0c0f13");
        const leaf = (w - 0.2) / 2;
        glass(g, x + 0.07, 0.5, leaf, doorTop - 0.58, 0.05);
        glass(g, x + 0.13 + leaf, 0.5, leaf, doorTop - 0.58, 0.05);
        g.fillStyle = "#c9ced6";
        g.fillRect(x + w / 2 - 0.15, 1.1, 0.04, 0.55);
        g.fillRect(x + w / 2 + 0.11, 1.1, 0.04, 0.55);
        g.fillStyle = "#e8b923";               // yellow handrails and step edge
        g.fillRect(x + 0.2, 0.62, 0.035, 1.25);
        g.fillRect(x + w - 0.24, 0.62, 0.035, 1.25);
        g.fillRect(x + 0.07, 0.46, w - 0.14, 0.05);
      }
      // panel seams, amber side lamps, engine vent, fuel flap
      g.fillStyle = "rgba(0,0,0,.16)";
      for (let x = 1.95; x < L - 0.6; x += 1.45) g.fillRect(x, 0.45, 0.022, decks === 2 ? 0.95 : 0.85);
      g.fillRect(0.2, 0.74, L - 0.4, 0.022);
      for (const x of [2.0, 5.3, 8.1, L - 1.6]) box(g, x, 0.62, 0.17, 0.08, 0.03, "#f59e0b");
      for (let i = 0; i < 6; i++) box(g, L - 1.25, 0.82 + i * 0.09, 0.7, 0.045, 0.02, "rgba(0,0,0,.45)");
      box(g, L - 2.55, 0.85, 0.34, 0.3, 0.05, "rgba(0,0,0,.14)");
      // side route display beside the front door
      const signY = decks === 2 ? 2.66 : 2.5;
      box(g, 1.95, signY, 1.0, 0.34, 0.04, "#0b0f14");
      lettering(g, route, 2.45, signY + 0.17, 0.28);
      for (const x of axles) {
        g.fillStyle = "#101216";
        g.beginPath();
        g.arc(x, WHEEL, WHEEL + 0.12, 0, Math.PI);
        g.fill();
        g.strokeStyle = "#2b3038";             // wheel arch trim
        g.lineWidth = 0.07;
        g.beginPath();
        g.arc(x, WHEEL, WHEEL + 0.14, 0, Math.PI);
        g.stroke();
      }
      box(g, L - 0.42, 0.9, 0.12, 0.5, 0.03, "#e5383b");
    });
  }

  function front(livery, decks, route) {
    const top = decks === 2 ? 4.4 : 3.05;
    const w = WIDTH - 0.36;
    return painted(w, 0.4, top - 0.05, (g) => {
      box(g, 0, 0.4, w, top - 0.45, 0.25, livery.mid);
      box(g, 0, 0.4, w, 0.5, 0.12, livery.low);
      if (decks === 2) {
        box(g, 0.06, 2.95, w - 0.12, 1.2, 0.35, "#0c0f13");
        glass(g, 0.13, 3.02, w - 0.26, 1.06, 0.3);
        box(g, 0.06, 2.4, w - 0.12, 0.55, 0.04, "#0c0f13");
        lettering(g, route, w / 2, 2.67, 0.36);
        box(g, 0.06, 1.05, w - 0.12, 1.32, 0.45, "#0c0f13");
        glass(g, 0.13, 1.12, w - 0.26, 1.18, 0.4);
      } else {
        box(g, 0.06, 1.05, w - 0.12, 1.88, 0.3, "#0c0f13");
        glass(g, 0.13, 1.12, w - 0.26, 1.34, 0.25);
        lettering(g, route, w / 2, 2.68, 0.36);
      }
      // driver and wheel behind the windscreen, then the wipers
      box(g, w * 0.62, 1.14, 0.5, 0.42, 0.16, "#5b8fb9");
      g.fillStyle = "#c89a7c";
      g.beginPath();
      g.arc(w * 0.62 + 0.25, 1.72, 0.14, 0, Math.PI * 2);
      g.fill();
      g.strokeStyle = "#05070a";
      g.lineWidth = 0.045;
      g.beginPath();
      g.arc(w * 0.62 + 0.25, 1.2, 0.2, 0, Math.PI);
      g.moveTo(w * 0.2, 1.14);
      g.lineTo(w * 0.46, 1.72);
      g.moveTo(w * 0.55, 1.14);
      g.lineTo(w * 0.81, 1.72);
      g.stroke();
      for (let i = 0; i < 3; i++) box(g, w / 2 - 0.36, 0.77 + i * 0.07, 0.72, 0.03, 0.015, "rgba(0,0,0,.4)");
      for (const x of [0.07, w - 0.19]) box(g, x, 0.91, 0.12, 0.14, 0.04, "#f59e0b");
      for (const x of [0.28, 0.5, w - 0.5, w - 0.28]) {
        g.fillStyle = "#fff6d5";
        g.beginPath();
        g.arc(x, 0.98, 0.085, 0, Math.PI * 2);
        g.fill();
      }
      box(g, w / 2 - 0.32, 0.55, 0.64, 0.16, 0.02, "#f2f2f2");
    });
  }

  // A horizontal slice of the body with rounded corners, seen from above.
  function slab(length, color, y0, y1, inset = 0) {
    const x = length / 2 - inset;
    const z = WIDTH / 2 - inset;
    const r = 0.22;
    const s = new THREE.Shape();
    s.moveTo(-x + r, -z);
    s.lineTo(x - r, -z);
    s.quadraticCurveTo(x, -z, x, -z + r);
    s.lineTo(x, z - r);
    s.quadraticCurveTo(x, z, x - r, z);
    s.lineTo(-x + r, z);
    s.quadraticCurveTo(-x, z, -x, z - r);
    s.lineTo(-x, -z + r);
    s.quadraticCurveTo(-x, -z, -x + r, -z);
    const geometry = new THREE.ExtrudeGeometry(s, { depth: y1 - y0, bevelEnabled: false, curveSegments: 8 });
    geometry.rotateX(-Math.PI / 2);
    const mesh = new THREE.Mesh(geometry, flat(color));
    mesh.position.y = y0;
    return mesh;
  }

  function wheel() {
    const group = new THREE.Group();
    const disc = (radius, depth, material, z) => {
      const mesh = new THREE.Mesh(new THREE.CylinderGeometry(radius, radius, depth, 28), material);
      mesh.rotation.x = Math.PI / 2;
      mesh.position.z = z;
      group.add(mesh);
    };
    disc(WHEEL, 0.34, dark, 0);
    disc(0.33, 0.03, rimMaterial, 0.18);
    disc(0.11, 0.06, flat("#6b7280"), 0.2);
    for (const [radius, tube, material] of [[0.33, 0.028, flat("#8b929c")], [0.43, 0.012, flat("#34373d")]]) {   // rim edge, tyre wall
      const ring = new THREE.Mesh(new THREE.TorusGeometry(radius, tube, 8, 32), material);
      ring.position.z = 0.185;
      group.add(ring);
    }
    for (let i = 0; i < 6; i++) {       // wheel nuts, so the turning shows
      const nut = new THREE.Mesh(new THREE.SphereGeometry(0.035, 8, 6), dark);
      nut.position.set(Math.cos((i * Math.PI) / 3) * 0.22, Math.sin((i * Math.PI) / 3) * 0.22, 0.2);
      group.add(nut);
    }
    return group;
  }

  const shadowTexture = (() => {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 64;
    const g = canvas.getContext("2d");
    const fade = g.createRadialGradient(32, 32, 4, 32, 32, 32);
    fade.addColorStop(0, "rgba(0,0,0,.4)");
    fade.addColorStop(1, "rgba(0,0,0,0)");
    g.fillStyle = fade;
    g.fillRect(0, 0, 64, 64);
    return new THREE.CanvasTexture(canvas);
  })();

  // The service number on a tag that rides above the bus, large enough to read from the page.
  // Outlined in the same colour as the Seats / Standing label on the board.
  function tag(route, full) {
    const colour = full ? "#fda4af" : "#6ee7b7";
    const canvas = document.createElement("canvas");
    canvas.width = 340;
    canvas.height = 200;
    const g = canvas.getContext("2d");
    g.fillStyle = "#0f1a17";
    g.beginPath();
    g.roundRect(4, 4, 332, 156, 40);
    g.moveTo(140, 158);
    g.lineTo(170, 194);
    g.lineTo(200, 158);
    g.fill();
    g.strokeStyle = colour;           // an outline, so the tag stands out in dark mode too
    g.lineWidth = 8;
    g.beginPath();
    g.roundRect(6, 6, 328, 152, 38);
    g.stroke();
    g.fillStyle = colour;
    g.font = "800 112px system-ui, sans-serif";
    g.textAlign = "center";
    g.textBaseline = "middle";
    g.fillText(route, 170, 88);
    const texture = new THREE.CanvasTexture(canvas);
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.anisotropy = 8;
    return new THREE.Mesh(new THREE.PlaneGeometry(2.72, 1.6), new THREE.MeshBasicMaterial({ map: texture, transparent: true }));
  }

  // A bus facing -x (it drives to the left), centred on x = 0.
  function makeBus([colour, decks, route, full]) {
    const livery = LIVERIES[colour];
    const top = decks === 2 ? 4.4 : 3.05;
    const axles = decks === 2 ? [2.45, 9.3, 10.7] : [2.65, 9.5];
    const L = LENGTH[decks];
    const bus = new THREE.Group();
    bus.add(slab(L, livery.low, 0.35, 0.9), slab(L, livery.mid, 0.9, top - 0.24), slab(L, livery.top, top - 0.24, top), slab(L, livery.top, top, top + 0.06, 0.25));
    if (decks === 1) {                  // roof air-conditioning unit
      const unit = new THREE.Mesh(new THREE.BoxGeometry(5.5, 0.28, 1.8), flat("#d7dce2"));
      unit.position.set(0.8, top + 0.2, 0);
      bus.add(unit);
    }

    for (const x of decks === 2 ? [-3.4, 0, 3.6] : [-4.4, 4.9]) {      // roof hatches
      const hatch = new THREE.Mesh(new THREE.BoxGeometry(0.9, 0.12, 1.1), flat("#e5e7eb"));
      hatch.position.set(x, top + 0.1, 0);
      bus.add(hatch);
    }
    const near = side(livery, decks, axles, route, full);
    near.position.z = WIDTH / 2 + 0.012;
    bus.add(near);
    const face = front(livery, decks, route);
    face.rotation.y = -Math.PI / 2;
    face.position.x = -L / 2 - 0.012;
    bus.add(face);

    bus.userData.wheels = [];
    for (const x of axles) {
      for (const z of [WIDTH / 2 - 0.12, -(WIDTH / 2 - 0.12)]) {
        const w = wheel();
        w.position.set(x - L / 2, WHEEL, z);
        if (z < 0) w.rotation.y = Math.PI;
        bus.add(w);
        bus.userData.wheels.push(w);
      }
    }
    for (const z of [WIDTH / 2 + 0.28, -(WIDTH / 2 + 0.28)]) {      // mirrors
      const arm = new THREE.Mesh(new THREE.BoxGeometry(0.07, 0.07, 0.45), dark);
      arm.position.set(-L / 2 - 0.12, 2.35, z - Math.sign(z) * 0.2);
      const mirror = new THREE.Mesh(new THREE.BoxGeometry(0.16, 0.5, 0.24), dark);
      mirror.position.set(-L / 2 - 0.18, 2.15, z);
      bus.add(arm, mirror);
    }
    const shadow = new THREE.Mesh(new THREE.PlaneGeometry(L + 2, WIDTH + 2), new THREE.MeshBasicMaterial({ map: shadowTexture, transparent: true, depthWrite: false }));
    shadow.rotation.x = -Math.PI / 2;
    shadow.position.y = 0.02;
    bus.add(shadow);
    const label = tag(route, full);
    label.position.set(0, top + 1.25, WIDTH / 2);
    bus.add(label);
    return bus;
  }

  const scene = new THREE.Scene();
  scene.add(new THREE.HemisphereLight(0xffffff, 0x777777, 2.1));
  const sun = new THREE.DirectionalLight(0xffffff, 1.2);
  sun.position.set(-6, 10, 8);
  scene.add(sun);

  const buses = FLEET.map(makeBus);
  buses.forEach((bus) => scene.add(bus));

  const loop = LOOP;
  const roadMaterial = new THREE.MeshBasicMaterial();
  const lineMaterial = new THREE.MeshBasicMaterial();
  const flatPlane = (w, d, material, x, y, z) => {
    const mesh = new THREE.Mesh(new THREE.PlaneGeometry(w, d), material);
    mesh.rotation.x = -Math.PI / 2;
    mesh.position.set(x, y, z);
    scene.add(mesh);
  };
  flatPlane(loop * 2, 5.4, roadMaterial, 0, -0.01, 0);
  for (let x = -loop; x < loop; x += 3) flatPlane(1.5, 0.14, lineMaterial, x, 0, 2.2);

  // The bus stop, on the near kerb just ahead of where the buses halt, so they pass behind it.
  const POLE_X = STOP_X - 1.8;
  const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.1, 0.1, 4), flat("#6b7280"));
  pole.position.set(POLE_X, 2, 2.9);
  const sign = painted(1.92, 0, 1.44, (g) => {
    g.scale(1.6, 1.6);
    box(g, 0, 0, 1.2, 0.9, 0.12, "#f59e0b");
    box(g, 0.08, 0.08, 1.04, 0.38, 0.05, "#ffffff");
    g.save();
    g.scale(0.01, -0.01);            // draw text in centimetres, the right way up
    g.textAlign = "center";
    g.textBaseline = "middle";
    g.font = "700 26px system-ui, sans-serif";
    g.fillStyle = "#1f2937";
    g.fillText(STOP_CODE, 60, -27);
    g.fillText("BUS STOP", 60, -68);
    g.restore();
  });
  sign.position.set(POLE_X, 4.55, 2.98);
  scene.add(pole, sign);

  // An oblique view: the camera stays level, so the road is horizontal, and everything is sheared
  // sideways by its depth so that the front of each bus shows next to the door side.
  const world = new THREE.Group();
  world.add(...scene.children.filter((child) => !child.isLight));
  world.matrixAutoUpdate = false;
  world.matrix.makeShear(0, 0, 0, 0, 0.8, 0);   // x += 0.8 * z
  scene.add(world);

  const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.1, 500);
  const tilt = 0.11;
  const target = new THREE.Vector3(0, 2.7, 0);
  camera.position.set(0, Math.sin(tilt), Math.cos(tilt)).multiplyScalar(120).add(target);
  camera.lookAt(target);

  const canvas = renderer.domElement;
  canvas.className = "road3d";
  canvas.setAttribute("aria-hidden", "true");
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  road.after(canvas);

  // The simulated arrivals screen above the stop, driven by the same timetable as the buses.
  const screen = document.createElement("div");
  screen.className = "board";
  screen.setAttribute("aria-hidden", "true");
  screen.innerHTML = `<div class="board-head"><b>Demo Stop</b> <span>${STOP_CODE}</span><em>Simulated</em></div><ol></ol>`;
  const rows = [0, 1, 2, 3].map(() => {
    const row = document.createElement("li");
    row.append(document.createElement("b"), document.createElement("span"), document.createElement("small"));
    screen.querySelector("ol").append(row);
    return row;
  });
  canvas.before(screen);

  function showArrivals(states) {
    states
      .map((state, i) => ({ ...state, route: FLEET[i][2], full: FLEET[i][3] }))
      .sort((x, y) => x.eta - y.eta)
      .slice(0, rows.length)
      .forEach((bus, i) => {
        const when = bus.atStop ? "Arr" : `${Math.ceil(bus.eta)} min`;   // one second here stands for a minute
        const [route, time, load] = rows[i].children;
        const room = bus.full ? "Standing" : "Seats";
        if (load.textContent !== room) load.textContent = room;
        rows[i].classList.toggle("full", bus.full);
        if (route.textContent !== bus.route) route.textContent = bus.route;
        if (time.textContent !== when) time.textContent = when;
        rows[i].classList.toggle("soon", bus.atStop || bus.eta <= 3);
      });
  }

  function resize() {
    const width = canvas.parentElement.clientWidth - 2 * parseFloat(getComputedStyle(canvas.parentElement).paddingLeft);
    renderer.setSize(width, HEIGHT_PX);
    // Look slightly to the right of the stop, so that its sign sits a third of the way across.
    // The 0.8 * 2.9 is how far the oblique view shifts things standing at the kerb.
    const centre = POLE_X + 0.8 * 2.9 + width / PX_PER_METRE / 6;
    camera.left = centre - width / PX_PER_METRE / 2;
    camera.right = centre + width / PX_PER_METRE / 2;
    camera.top = HEIGHT_PX / PX_PER_METRE / 2;
    camera.bottom = -camera.top;
    camera.updateProjectionMatrix();
  }

  function theme() {
    const style = getComputedStyle(document.documentElement);
    roadMaterial.color.set(style.getPropertyValue("--road").trim());
    lineMaterial.color.set(style.getPropertyValue("--bg").trim());
  }

  function draw(seconds) {
    const states = buses.map((bus, i) => {
      const state = busAt(i, seconds);
      let front = STOP_X - state.past;          // they drive towards -x
      if (front < -loop / 2) front += loop;     // far off screen: come round again from the right
      bus.position.x = front + LENGTH[FLEET[i][1]] / 2;
      for (const w of bus.userData.wheels) w.rotation.z = (w.rotation.y ? -1 : 1) * (state.driven / WHEEL);
      return state;
    });
    showArrivals(states);
    renderer.render(scene, camera);
  }

  const STILL = 0.5;       // a moment with a bus standing at the stop
  const still = window.matchMedia("(prefers-reduced-motion: reduce)");
  let visible = true;
  let frame = 0;
  const tick = (ms) => {
    draw(ms / 1000);
    frame = requestAnimationFrame(tick);
  };
  // Animate only while on screen, and not at all for visitors who ask for reduced motion.
  function update() {
    cancelAnimationFrame(frame);
    if (visible && !still.matches) frame = requestAnimationFrame(tick);
    else draw(STILL);
  }

  theme();
  resize();
  draw(STILL);
  road.style.display = "none";
  window.addEventListener("resize", () => { resize(); update(); });
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { theme(); update(); });
  new MutationObserver(() => { theme(); update(); }).observe(document.documentElement, { attributeFilter: ["data-theme"] });
  still.addEventListener("change", update);
  new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; update(); }).observe(canvas);
})();
