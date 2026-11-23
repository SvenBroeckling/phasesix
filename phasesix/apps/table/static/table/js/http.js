// @ts-check
import { t } from "./i18n.js";

/**
 * JSON requests of the table client. The table's endpoints always answer JSON; anything else is
 * an error, never a result. In particular, an expired session gets the login page (a redirect, or
 * an HTML 403 from the login or CSRF check), which must not read as success.
 */

/** The user has to log in again: the session expired or the CSRF cookie is gone. */
export class SessionExpiredError extends Error {
  constructor() {
    super(t("session.expired"));
    this.name = "SessionExpiredError";
  }
}

/** A refusal of the server: its `error` text as the message, with `code` and the whole answer. */
export class HttpError extends Error {
  /**
   * @param {string} message
   * @param {number} status
   * @param {Record<string, any>} body
   */
  constructor(message, status, body) {
    super(message);
    this.name = "HttpError";
    this.status = status;
    /** The server's reason (`code`), e.g. `already` when a picture is kept already. */
    this.code = typeof body.code === "string" ? body.code : null;
    this.body = body;
  }
}

/**
 * Fetch a JSON endpoint of the table. Redirects are not followed.
 * @param {string} url
 * @param {RequestInit} [init]
 * @returns {Promise<any>}  the parsed JSON body of a 2xx answer
 * @throws {SessionExpiredError | HttpError | Error}  an HttpError with the server's `error` text
 *   and `code` when it sends one; a translated "could not be reached" when the network fails (the
 *   TypeError as its `cause`); an abort's own error or reason, and anything else, as thrown
 */
export async function fetchJson(url, init = {}) {
  let response;
  try {
    response = await fetch(url, {
      credentials: "same-origin",
      redirect: "manual",
      ...init,
      headers: { Accept: "application/json", ...init.headers },
    });
  } catch (error) {
    // No answer at all (offline, server down): fetch rejects with a TypeError whose text ("Failed
    // to fetch", "NetworkError when attempting to fetch resource.") means nothing to a player, so it
    // becomes ours, with the original as its cause. An abort (an AbortError, or the reason given to
    // abort()) and any other error stay as they are, so a programming error is not hidden.
    if (error instanceof TypeError && !init.signal?.aborted) {
      throw new Error(t("request.failed"), { cause: error });
    }
    throw error;
  }
  if (response.type === "opaqueredirect" || response.redirected) throw new SessionExpiredError();
  const isJson = (response.headers.get("Content-Type") || "").includes("json");
  const body = isJson ? await response.json().catch(() => null) : null;
  if (!isJson || body === null) {
    // A login or CSRF page instead of an answer of ours.
    if (response.ok || response.status === 401 || response.status === 403) throw new SessionExpiredError();
    throw new Error(`${response.status} ${response.statusText}`);
  }
  if (!response.ok) throw new HttpError(body.error || body.message || `${response.status} ${response.statusText}`, response.status, body);
  return body;
}
