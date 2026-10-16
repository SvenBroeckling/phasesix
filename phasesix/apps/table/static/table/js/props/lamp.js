// @ts-check
/**
 * A procedural electric table lamp in metres (y up, standing on y = 0), in the clean Phase Six
 * look: a graphite base and stem, an off-white drum shade with a thin blue rim and a glowing
 * bulb.
 */

/**
 * @param {any} THREE
 * @returns {{object: any, anchor: any, flicker: (n: number) => void}}
 */
export function buildLamp(THREE) {
  const group = new THREE.Group();
  const graphite = new THREE.MeshStandardMaterial({ color: 0x2b3038, metalness: 0.7, roughness: 0.35 });

  const base = new THREE.Mesh(new THREE.CylinderGeometry(0.085, 0.09, 0.016, 48), graphite);
  base.position.y = 0.008;
  const foot = new THREE.Mesh(new THREE.CylinderGeometry(0.02, 0.026, 0.02, 24), graphite);
  foot.position.y = 0.026;
  const stem = new THREE.Mesh(new THREE.CylinderGeometry(0.007, 0.007, 0.28, 16), graphite);
  stem.position.y = 0.17;
  group.add(base, foot, stem);

  // The shade: an open drum, lit from inside.
  const shade = new THREE.Mesh(
    new THREE.CylinderGeometry(0.12, 0.175, 0.15, 56, 1, true),
    new THREE.MeshStandardMaterial({
      color: 0xeef1f4,
      roughness: 0.85,
      side: THREE.DoubleSide,
      emissive: 0xfff2dc,
      emissiveIntensity: 0.45,
    }),
  );
  shade.position.y = 0.33;
  const accent = new THREE.MeshStandardMaterial({ color: 0x4f8fdb, emissive: 0x2c6fc9, emissiveIntensity: 0.6, metalness: 0.4, roughness: 0.3 });
  const rimBottom = new THREE.Mesh(new THREE.TorusGeometry(0.175, 0.004, 8, 64), accent);
  rimBottom.rotation.x = Math.PI / 2;
  rimBottom.position.y = 0.255;
  const rimTop = new THREE.Mesh(new THREE.TorusGeometry(0.12, 0.003, 8, 56), accent);
  rimTop.rotation.x = Math.PI / 2;
  rimTop.position.y = 0.405;
  group.add(shade, rimBottom, rimTop);

  const bulb = new THREE.Mesh(
    new THREE.SphereGeometry(0.032, 20, 14),
    new THREE.MeshBasicMaterial({ color: 0xfffaf0 }),
  );
  bulb.position.y = 0.31;
  group.add(bulb);

  return { object: group, anchor: new THREE.Vector3(0, 0.3, 0), flicker: () => {} };
}
