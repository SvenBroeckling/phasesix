import { dispatch } from "./common.js";

// Content set with innerHTML does not apply `autofocus`: focus it, so the keyboard stays where
// the rendered response says (the field with an error, the row just changed).
function focusAutofocus(container) {
    const element = container.querySelector("[autofocus]");
    if (element) {
        element.focus({ preventScroll: false });
    }
}

document.addEventListener("submit", (event) => {
    const form = event.target;
    const container = form.closest(".fetch-form-container");
    const close = form.dataset.fetchFormClose;
    const eventAfter = form.dataset.fetchFormEventAfter;
    const eventOnRender = form.dataset.fetchFormEventOnRender;
    // Render the page the success redirect leads to instead of nothing.
    const followRedirect = form.dataset.fetchFormFollowRedirect === "true";

    function add_class(selector, className) {
        let elem = form.querySelector(selector);
        if (elem) {
            elem.classList.add(className);
        }
    }

    function remove_class(selector, className) {
        let elem = form.querySelector(selector);
        if (elem) {
            elem.classList.remove(className);
        }
    }

    function flashMessageOnButton(messageDataAttribute) {
        let button = form.querySelector('[type="submit"]');
        if (button) {
            let message = button.dataset[messageDataAttribute];
            if (!message) {
                return;
            }
            let oldText = button.innerHTML;
            button.innerHTML = message;
            setTimeout(() => {
                button.innerHTML = oldText;
            }, 1000);
        }
    }

    // A followed redirect is a success only on this site and not to the login page.
    function isFollowedSuccess(response) {
        if (!followRedirect || !response.redirected || !response.ok) {
            return false;
        }
        const url = new URL(response.url);
        return url.origin === window.location.origin && url.pathname !== document.body.dataset.loginUrl;
    }

    function setButtonState(state = "enabled") {
        if (state === "enabled") {
            add_class(".form-submit-spinner", "d-none");
            remove_class('[type="submit"]', "disabled");
        } else {
            remove_class(".form-submit-spinner", "d-none");
            add_class('[type="submit"]', "disabled");
        }
    }

    if (form.dataset.fetchForm) {
        event.preventDefault();
        setButtonState("disabled");

        const formData = new FormData(form);
        if (formData.has("image-clear")) {
            formData.delete("image");
        } else {
            if (form._UploadImageBlob) {
                formData.set("image", form._UploadImageBlob);
            }
        }

        fetch(form.getAttribute("action"), {
            method: "POST",
            body: formData,
            mode: "same-origin",
            redirect: followRedirect ? "follow" : "manual",
            headers: {
                "X-CSRFToken": document.querySelector("body").dataset.csrfToken,
            },
        })
            .then((response) => {
                if (isFollowedSuccess(response)) {
                    form.dispatchEvent(new CustomEvent("fetch-form:success", { bubbles: true }));
                    return response.text().then((text) => {
                        setButtonState("enabled");
                        container.innerHTML = text;
                        htmx.process(container);
                        focusAutofocus(container);
                        dispatch(eventAfter);
                        return undefined;
                    });
                }
                if (response.status === 302 || response.status === 0) {
                    flashMessageOnButton("success");
                    form.dispatchEvent(new CustomEvent("fetch-form:success", { bubbles: true }));
                    return null; // Django View success_url redirect
                }
                flashMessageOnButton("danger");
                form.dispatchEvent(new CustomEvent("fetch-form:error", { bubbles: true }));
                return response.text();
            })
            .then((text) => {
                if (text === undefined) {
                    return; // followed redirect, already rendered
                }
                setButtonState("enabled");
                if (text === null || text === "") {
                    if (close === "all") {
                        dispatch("sidebar-right-hide,modal-hide");
                    }
                    if (close === "sidebar") {
                        dispatch("sidebar-right-hide");
                    } else if (close === "modal") {
                        dispatch("modal-hide");
                    }
                    dispatch(eventAfter);
                } else {
                    // The form came back with errors: its htmx (a picker's search, for
                    // one) needs processing like the content of a fresh sidebar.
                    container.innerHTML = text;
                    htmx.process(container);
                    focusAutofocus(container);
                    dispatch(eventOnRender);
                }
            })
            .catch(() => {
                // A network error, or a redirect off this site.
                setButtonState("enabled");
                flashMessageOnButton("danger");
                form.dispatchEvent(new CustomEvent("fetch-form:error", { bubbles: true }));
            });
        event.preventDefault();
    }

    if (form.dataset.submitLoading && !form.dataset.fetchForm) {
        const spinner = form.querySelector(".form-submit-spinner");
        if (spinner) {
            spinner.classList.remove("d-none");
        }
        const submitButton = form.querySelector('[type="submit"]');
        if (submitButton) {
            submitButton.classList.add("disabled");
            submitButton.disabled = true;
        }
    }
});
