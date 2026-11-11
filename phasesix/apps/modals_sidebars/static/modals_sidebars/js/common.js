/* eventString: comma separated string of event names to dispatch */
export function dispatch(eventString) {
    if (eventString) {
        for (let e of eventString.split(",")) {
            document.dispatchEvent(
                new CustomEvent(e, {
                    detail: null,
                    bubbles: true,
                }),
            );
        }
    }
}

/* url if it leads to this site (same origin, relative or absolute), else null. */
export function sameOriginUrl(url) {
    if (typeof url !== "string" || !url) {
        return null;
    }
    try {
        return new URL(url, window.location.href).origin === window.location.origin ? url : null;
    } catch {
        return null;
    }
}
