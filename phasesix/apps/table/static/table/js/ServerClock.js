// @ts-check

/**
 * The server's clock as seen from this client. Playback times (`data.playback.updated_at`) are
 * stamped by the server, so clients must compare them with server time, not with their own
 * clock: a client clock running 4 s ahead would otherwise play 4 s ahead.
 *
 * The offset is taken from `server_time` in every `state` message (connect and each resync).
 * The message took about half a round trip to arrive, which is negligible for playback sync.
 */
export class ServerClock {
  constructor() {
    /** Server time minus client time, in ms. */
    this.offset = 0;
  }

  /**
   * @param {number} serverTime  ms epoch on the server when it sent the message
   * @param {number} [receivedAt]  client ms epoch when the message arrived
   */
  update(serverTime, receivedAt = Date.now()) {
    if (Number.isFinite(serverTime) && serverTime > 0) this.offset = serverTime - receivedAt;
  }

  /** Current server time in ms epoch. */
  now() {
    return Date.now() + this.offset;
  }
}

/** The page-wide server clock, updated by the sync client. */
export const serverClock = new ServerClock();
