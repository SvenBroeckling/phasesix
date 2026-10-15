// @ts-check

/**
 * Minimal typed event emitter. `T` maps event names to their payload type.
 * @template {Record<string, any>} T
 */
export class Emitter {
  constructor() {
    /** @type {Map<keyof T, Set<(payload: any) => void>>} */
    this._handlers = new Map();
  }

  /**
   * @template {keyof T} K
   * @param {K} event
   * @param {(payload: T[K]) => void} handler
   * @returns {() => void} unsubscribe function
   */
  on(event, handler) {
    let set = this._handlers.get(event);
    if (!set) {
      set = new Set();
      this._handlers.set(event, set);
    }
    set.add(handler);
    return () => set.delete(handler);
  }

  /**
   * @template {keyof T} K
   * @param {K} event
   * @param {T[K]} payload
   */
  emit(event, payload) {
    const set = this._handlers.get(event);
    if (!set) return;
    for (const handler of [...set]) {
      try {
        handler(payload);
      } catch (error) {
        console.error(`[table] ${String(event)} handler failed`, error);
      }
    }
  }
}
