import { dispatch } from "./common.js";

const actionTriggerListener = (event) => {
    let actionTrigger = event.target.closest("[data-action-trigger-url]");
    if (actionTrigger) {
        // data-action-trigger-event-type picks the event (modals_sidebars.md), click by default.
        if (
            event.type ===
            (actionTrigger.dataset.actionTriggerEventType || "click")
        ) {
            event.preventDefault();

            const confirmMessage = actionTrigger.dataset.actionTriggerConfirm;
            if (confirmMessage && !window.confirm(confirmMessage)) {
                return;
            }

            const spinner = actionTrigger.querySelector(
                ".action-trigger-spinner"
            );
            if (spinner) {
                spinner.classList.remove("d-none");
            }
            if ("disabled" in actionTrigger) {
                actionTrigger.disabled = true;
            } else {
                actionTrigger.classList.add("disabled");
            }

            const url = actionTrigger.dataset.actionTriggerUrl;
            const eventAfter = actionTrigger.dataset.actionTriggerEventAfter;
            const method = actionTrigger.dataset.actionTriggerMethod || "POST";

            fetch(url, {
                method: method.toUpperCase(),
                redirect: "manual",
                headers: {
                    mode: "same-origin",
                    "X-CSRFToken":
                        document.querySelector("body").dataset.csrfToken,
                },
            })
                .then(async (response) => {
                    // Many action views answer with a redirect to the sheet; with
                    // redirect: "manual" that is an opaque response, not a failure.
                    const redirected = response.type === "opaqueredirect";
                    if (!response.ok && !redirected) {
                        // A view may explain the refusal as {"error": "..."}.
                        const data = await response.json().catch(() => null);
                        document.dispatchEvent(
                            new CustomEvent("action-trigger:error", {
                                detail: {
                                    trigger: actionTrigger,
                                    status: response.status,
                                    data: data,
                                },
                            }),
                        );
                        throw new Error("Action request failed");
                    }
                    const responseEvent =
                        actionTrigger.dataset.actionTriggerResponseEvent;
                    if (!responseEvent || redirected) {
                        return null;
                    }
                    return response.json();
                })
                .then((data) => {
                    if (data !== null) {
                        document.dispatchEvent(
                            new CustomEvent(
                                actionTrigger.dataset.actionTriggerResponseEvent,
                                {
                                    detail: { data: data, trigger: actionTrigger },
                                },
                            ),
                        );
                    }
                    dispatch(eventAfter);
                })
                .catch((error) => {
                    console.error("Action request failed", error);
                })
                .finally(() => {
                    if (spinner) {
                        spinner.classList.add("d-none");
                    }
                    if ("disabled" in actionTrigger) {
                        actionTrigger.disabled = false;
                    } else {
                        actionTrigger.classList.remove("disabled");
                    }
                });
        }
    }
};

document.addEventListener("DOMContentLoaded", () => {
    document.addEventListener("click", actionTriggerListener);
    document.addEventListener("change", actionTriggerListener);
});
