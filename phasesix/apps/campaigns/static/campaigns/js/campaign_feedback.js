// Feedback on the campaign page (campaign_detail.html), for every tab:
// - "campaign-announce" (detail: {message, assertive}) reads a message to screen readers through one
//   live region that outlives the tabs' refreshes.
// - A failed action trigger (action_trigger.js dispatches "action-trigger:error") on the page is no longer
//   silent: the trigger's own place shows it when it has one ("campaign-action-error" is cancelable, see
//   campaign_homebrew.js), otherwise a toast does, with the view's {"error": "..."} or the page's text
//   (data-action-error-title / data-action-error-message on [data-app="campaigns"]).
(function () {
    "use strict";

    let region = null;

    function liveRegion() {
        if (!region) {
            region = document.createElement("div");
            region.className = "visually-hidden";
            region.setAttribute("aria-live", "polite");
            region.setAttribute("aria-atomic", "true");
            region.dataset.campaignLive = "";
            document.body.appendChild(region);
        }
        return region;
    }

    function announce(message, assertive) {
        if (!message) {
            return;
        }
        const live = liveRegion();
        live.setAttribute("aria-live", assertive ? "assertive" : "polite");
        // Emptied first, so the same message twice is read twice.
        live.textContent = "";
        setTimeout(function () {
            live.textContent = message;
        }, 60);
    }

    function escapeHtml(text) {
        const span = document.createElement("span");
        span.textContent = text;
        return span.innerHTML;
    }

    // In place before the first message: a region inserted together with its text is missed by
    // some screen readers.
    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", liveRegion);
    } else {
        liveRegion();
    }

    document.addEventListener("campaign-announce", function (event) {
        const detail = event.detail || {};
        announce(detail.message, detail.assertive);
    });

    document.addEventListener("action-trigger:error", function (event) {
        const detail = event.detail || {};
        const trigger = detail.trigger;
        const page = trigger && trigger.closest && trigger.closest('[data-app="campaigns"]');
        if (!page) {
            return;
        }
        const own = detail.data && typeof detail.data.error === "string" ? detail.data.error : "";
        const message = own || page.dataset.actionErrorMessage || "";
        const local = new CustomEvent("campaign-action-error", {
            cancelable: true,
            detail: { trigger: trigger, status: detail.status, message: message },
        });
        if (!document.dispatchEvent(local)) {
            // Shown where the user acted; still read out at once.
            announce(message, true);
            return;
        }
        if (typeof Toast === "undefined") {
            announce(message, true);
            return;
        }
        Toast.setPlacement(TOAST_PLACEMENT.BOTTOM_LEFT);
        Toast.create({
            title: page.dataset.actionErrorTitle || "",
            message: escapeHtml(message),
            status: TOAST_STATUS.DANGER,
            timeout: 8000,
        });
    });
})();
