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

/**
 * Fetch a JSON endpoint of the table. Redirects are not followed.
 * @param {string} url
 * @param {RequestInit} [init]
 * @returns {Promise<any>}  the parsed JSON body of a 2xx answer
 * @throws {SessionExpiredError | Error}  with the server's `error` text when it sends one
 */
export async function fetchJson(url, init = {}) {
  const response = await fetch(url, {
    credentials: "same-origin",
    redirect: "manual",
    ...init,
    headers: { Accept: "application/json", ...init.headers },
  });
  if (response.type === "opaqueredirect" || response.redirected) throw new SessionExpiredError();
  const isJson = (response.headers.get("Content-Type") || "").includes("json");
  const body = isJson ? await response.json().catch(() => null) : null;
  if (!isJson || body === null) {
    // A login or CSRF page instead of an answer of ours.
    if (response.ok || response.status === 401 || response.status === 403) throw new SessionExpiredError();
    throw new Error(`${response.status} ${response.statusText}`);
  }
  if (!response.ok) throw new Error(body.error || body.message || `${response.status} ${response.statusText}`);
  return body;
}
