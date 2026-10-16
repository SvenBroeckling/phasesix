// Live 3D preview of a table prop's .glb on its admin change form, with the table's three.js.
// Drag to turn it, scroll to zoom. The grid has 10 cm cells; the info line compares the
// prop's size with the model's own extent (glTF units are metres).

const MAX_PIXEL_RATIO = 2;

async function preview(root) {
  const canvas = root.querySelector("canvas");
  const info = root.querySelector(".table-prop-preview__info");
  let THREE;
  let GLTFLoader;
  try {
    // The page's import map versions both URLs like the table does, so the loader's own
    // import of three is the same module instance.
    THREE = await import(root.dataset.three);
    ({ GLTFLoader } = await import(root.dataset.loader));
  } catch (error) {
    info.textContent = `3D preview unavailable (${error.message})`;
    return;
  }
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, MAX_PIXEL_RATIO));
  const scene = new THREE.Scene();
  scene.add(new THREE.HemisphereLight(0xffffff, 0x444455, 1.6));
  const sun = new THREE.DirectionalLight(0xffffff, 2.2);
  sun.position.set(2, 4, 3);
  scene.add(sun);
  const camera = new THREE.PerspectiveCamera(35, 1, 0.001, 1000);
  const turntable = new THREE.Group();
  scene.add(turntable);

  let gltf;
  try {
    gltf = await new GLTFLoader().loadAsync(root.dataset.modelUrl);
  } catch (error) {
    info.textContent = `The model could not be loaded (${error.message || error})`;
    return;
  }
  const model = gltf.scene;
  const box = new THREE.Box3().setFromObject(model);
  const extent = box.getSize(new THREE.Vector3());
  const centre = box.getCenter(new THREE.Vector3());
  model.position.sub(new THREE.Vector3(centre.x, box.min.y, centre.z));
  turntable.add(model);

  const reach = Math.max(extent.x, extent.y, extent.z, 0.1);
  const cells = Math.max(2, Math.ceil(Math.max(extent.x, extent.z) / 0.1) + 2);
  const grid = new THREE.GridHelper(cells * 0.1, cells, 0x666a77, 0x3a3d47);
  scene.add(grid);

  const size = Number(root.dataset.size);
  const modelSize = Math.max(extent.x, extent.z);
  info.textContent = root.dataset.labelSize
    .replace("{size}", size.toLocaleString(undefined, { maximumFractionDigits: 3 }))
    .replace("{model}", modelSize.toLocaleString(undefined, { maximumFractionDigits: 3 }));

  let yaw = 0.6;
  let pitch = 0.45;
  let distance = reach * 2.4;
  const draw = () => {
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    if (canvas.width !== Math.round(width * renderer.getPixelRatio())) {
      renderer.setSize(width, height, false);
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
    }
    camera.position.set(
      Math.sin(yaw) * Math.cos(pitch) * distance,
      Math.sin(pitch) * distance + extent.y / 2,
      Math.cos(yaw) * Math.cos(pitch) * distance,
    );
    camera.lookAt(0, extent.y / 2, 0);
    renderer.render(scene, camera);
  };

  let drag = null;
  canvas.addEventListener("pointerdown", (event) => {
    drag = { x: event.clientX, y: event.clientY };
    canvas.setPointerCapture(event.pointerId);
  });
  canvas.addEventListener("pointermove", (event) => {
    if (!drag) return;
    yaw -= (event.clientX - drag.x) * 0.01;
    pitch = Math.min(1.4, Math.max(-0.2, pitch + (event.clientY - drag.y) * 0.01));
    drag = { x: event.clientX, y: event.clientY };
    draw();
  });
  canvas.addEventListener("pointerup", () => (drag = null));
  canvas.addEventListener(
    "wheel",
    (event) => {
      event.preventDefault();
      distance = Math.min(reach * 10, Math.max(reach * 0.6, distance * (event.deltaY > 0 ? 1.1 : 0.9)));
      draw();
    },
    { passive: false },
  );
  window.addEventListener("resize", draw);
  draw();
  root.dataset.ready = "true";
}

for (const root of document.querySelectorAll(".table-prop-preview[data-model-url]")) preview(root);
