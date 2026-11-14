// @ts-check
/**
 * Switches a device remembers in `localStorage`: only the setting that differs from the default is
 * stored ("0" for an off that is on by default, "1" for an on that is off by default). Without
 * storage (private mode) the default is read and the caller's own state holds for the page.
 */

/**
 * @param {string} key
 * @param {boolean} fallback  the default
 */
export function readStoredFlag(key, fallback) {
  try {
    return window.localStorage.getItem(key) === (fallback ? "0" : "1") ? !fallback : fallback;
  } catch {
    return fallback;
  }
}

/**
 * @param {string} key
 * @param {boolean} value
 * @param {boolean} fallback  the default
 */
export function writeStoredFlag(key, value, fallback) {
  try {
    if (value === fallback) window.localStorage.removeItem(key);
    else window.localStorage.setItem(key, value ? "1" : "0");
  } catch {
    // Private mode without storage: the switch holds for this page only.
  }
}
