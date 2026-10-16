// @ts-check
/**
 * A procedural candle in metres (y up, standing on y = 0): a brass dish, a wax pillar with a
 * few drips, a wick and a flame that `flicker` animates.
 */

/**
 * @param {any} THREE
 * @returns {{object: any, anchor: any, flicker: (n: number) => void}}  `anchor` is where the
 *   light sits; `flicker` takes a noise value in -1…1
 */
export function buildCandle(THREE) {
  const group = new THREE.Group();
  const brass = new THREE.MeshStandardMaterial({ color: 0xb48a3c, metalness: 0.85, roughness: 0.32 });
  const wax = new THREE.MeshStandardMaterial({
    color: 0xece0c4,
    roughness: 0.55,
    emissive: 0xffa040,
    emissiveIntensity: 0.06,
  });

  // The dish: a shallow plate with a raised rim.
  const dish = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.054, 0.008, 40), brass);
  dish.position.y = 0.004;
  const rim = new THREE.Mesh(new THREE.TorusGeometry(0.057, 0.0035, 8, 40), brass);
  rim.rotation.x = Math.PI / 2;
  rim.position.y = 0.009;
  group.add(dish, rim);

  // The pillar: slightly uneven, with a hollow melted top.
  const profile = [
    [0, 0.008],
    [0.022, 0.008],
    [0.0225, 0.04],
    [0.0218, 0.08],
    [0.0222, 0.1],
    [0.019, 0.104],
    [0.012, 0.099],
    [0, 0.098],
  ].map(([x, y]) => new THREE.Vector2(x, y));
  const pillar = new THREE.Mesh(new THREE.LatheGeometry(profile, 32), wax);
  group.add(pillar);
  for (const [angle, height, length] of [[0.4, 0.088, 1], [2.1, 0.082, 1.4], [3.7, 0.09, 0.8], [5.2, 0.085, 1.1]]) {
    const drip = new THREE.Mesh(new THREE.SphereGeometry(0.005, 10, 8), wax);
    drip.scale.set(1, 2.6 * length, 0.9);
    drip.position.set(Math.cos(angle) * 0.0215, height, Math.sin(angle) * 0.0215);
    group.add(drip);
  }

  // The wick.
  const wick = new THREE.Mesh(
    new THREE.CylinderGeometry(0.0011, 0.0013, 0.012, 6),
    new THREE.MeshStandardMaterial({ color: 0x24170e, roughness: 0.9 }),
  );
  wick.position.y = 0.104;
  group.add(wick);

  // The flame: a glowing teardrop with a pale core, drawn additively.
  const flame = new THREE.Group();
  flame.position.y = 0.106;
  const tear = (/** @type {number} */ width, /** @type {number} */ height) =>
    new THREE.LatheGeometry(
      [0, 0.15, 0.35, 0.55, 0.75, 0.9, 1].map((t) => new THREE.Vector2(Math.sin(Math.PI * t) ** 0.8 * (1 - t * 0.55) * width, t * height)),
      20,
    );
  const outer = new THREE.Mesh(
    tear(0.0075, 0.034),
    new THREE.MeshBasicMaterial({ color: 0xffb347, transparent: true, opacity: 0.85, blending: THREE.AdditiveBlending, depthWrite: false }),
  );
  const core = new THREE.Mesh(
    tear(0.0035, 0.018),
    new THREE.MeshBasicMaterial({ color: 0xfff4d6, transparent: true, opacity: 0.95, blending: THREE.AdditiveBlending, depthWrite: false }),
  );
  core.position.y = 0.002;
  flame.add(outer, core);
  group.add(flame);

  return {
    object: group,
    anchor: new THREE.Vector3(0, 0.125, 0),
    flicker: (n) => {
      flame.scale.set(1 - n * 0.08, 1 + n * 0.22, 1 - n * 0.08);
      flame.rotation.z = n * 0.06;
    },
  };
}
