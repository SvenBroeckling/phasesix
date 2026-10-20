import { dispatch } from "./common.js";

// Inline editing: a [data-inline-edit] region shows a rendered value and turns
// into an editor for its raw value on click (or Enter/F2). Blur and Ctrl+Enter
// save one field via POST, Escape restores. Regions with data-inline-edit-auto
// hold their own control and save on change. See modals_sidebars.md.

const SAVED_MS = 1600;
const TEXT_REGIONS = "[data-inline-edit]:not([data-inline-edit-auto])";

// Open editors are tracked per region; a region replaced by an htmx swap is
// found again by its url and field.
const sessions = new Map();
let carried = [];

const labels = (() => {
    const fallback = { saving: "Saving…", saved: "Saved", failed: "Not saved" };
    const element = document.getElementById("inline-edit-labels");
    if (!element) {
        return fallback;
    }
    try {
        return { ...fallback, ...JSON.parse(element.textContent) };
    } catch (error) {
        return fallback;
    }
})();

const keyOf = (region) =>
    region.dataset.inlineEditUrl + "|" + region.dataset.inlineEditField;

const findRegion = (key) =>
    Array.from(document.querySelectorAll("[data-inline-edit]")).find(
        (region) => keyOf(region) === key,
    ) || null;

// The region for a key as it is on the page now, after any swap.
const liveRegion = (region, key) =>
    region.isConnected ? region : findRegion(key);

const rawTemplate = (region) =>
    region.querySelector("template[data-inline-edit-raw]");

const readRaw = (region) => {
    const template = rawTemplate(region);
    return template ? template.content.textContent : "";
};

const writeRaw = (region, value) => {
    const template = rawTemplate(region);
    if (template) {
        template.content.textContent = value;
    }
};

const display = (region) => region.querySelector("[data-inline-edit-display]");

const csrfToken = () => document.body.dataset.csrfToken;

function prepare(scope) {
    const root = scope && scope.querySelectorAll ? scope : document;
    const regions = Array.from(root.querySelectorAll(TEXT_REGIONS));
    if (root.matches && root.matches(TEXT_REGIONS)) {
        regions.push(root);
    }
    regions.forEach((region) => {
        if (!region.hasAttribute("tabindex")) {
            region.tabIndex = 0;
        }
    });
}

// Status: a spinner while saving, then a short tick ---------------------

function status(region) {
    let element = region.querySelector(":scope > .inline-edit-status");
    if (!element) {
        element = document.createElement("span");
        element.className = "inline-edit-status";
        element.setAttribute("role", "status");
        region.append(element);
    }
    return element;
}

function setStatus(region, state) {
    const element = status(region);
    clearTimeout(Number(element.dataset.timer));
    region.classList.toggle("is-inline-saving", state === "saving");
    region.classList.toggle("is-inline-saved", state === "saved");
    if (state === "saving") {
        element.innerHTML =
            '<span class="spinner-border spinner-border-sm" aria-hidden="true"></span>' +
            '<span class="visually-hidden"></span>';
        element.lastChild.textContent = labels.saving;
    } else if (state === "saved") {
        element.innerHTML =
            '<i class="fas fa-check" aria-hidden="true"></i><span class="visually-hidden"></span>';
        element.lastChild.textContent = labels.saved;
        element.dataset.timer = String(
            setTimeout(() => setStatus(region, null), SAVED_MS),
        );
    } else {
        element.innerHTML = "";
    }
}

// Errors ------------------------------------------------------------------

// Bootstrap shows .invalid-feedback after an .is-invalid sibling.
function feedback(region, control) {
    let element = region.querySelector(".inline-edit-feedback");
    if (!element) {
        element = document.createElement("div");
        element.className = "invalid-feedback inline-edit-feedback";
        control.after(element);
    }
    return element;
}

function showError(region, control, message) {
    control.classList.add("is-invalid");
    feedback(region, control).textContent = message;
}

function clearError(region, control) {
    control.classList.remove("is-invalid");
    const element = region.querySelector(".inline-edit-feedback");
    if (element) {
        element.remove();
    }
}

async function post(url, body) {
    const response = await fetch(url, {
        method: "POST",
        body: body,
        headers: { "X-CSRFToken": csrfToken() },
    });
    let data = null;
    try {
        data = await response.json();
    } catch (error) {
        data = null;
    }
    if (!response.ok || !data) {
        throw new Error((data && data.error) || labels.failed);
    }
    return data;
}

function saved(region, data) {
    if (data.html !== undefined && display(region)) {
        display(region).innerHTML = data.html;
    }
    if (typeof data.value === "string") {
        writeRaw(region, data.value);
    }
    setStatus(region, "saved");
    region.dispatchEvent(
        new CustomEvent("inline-edit:saved", {
            bubbles: true,
            detail: { field: region.dataset.inlineEditField, data: data },
        }),
    );
    dispatch(region.dataset.inlineEditEventAfter);
}

// Text regions --------------------------------------------------------------

function grow(editor) {
    if (editor.tagName !== "TEXTAREA") {
        return;
    }
    editor.style.height = "auto";
    editor.style.height =
        editor.scrollHeight + editor.offsetHeight - editor.clientHeight + "px";
}

function open(region, options = {}) {
    if (sessions.has(region)) {
        return sessions.get(region);
    }
    const shown = display(region);
    const multiline = region.dataset.inlineEditMultiline === "true";
    const editor = document.createElement(multiline ? "textarea" : "input");
    if (multiline) {
        editor.rows = 2;
    } else {
        editor.type = "text";
    }
    editor.className = "form-control inline-edit-editor";
    editor.setAttribute(
        "aria-label",
        region.dataset.inlineEditLabel || region.dataset.inlineEditField,
    );
    if (region.dataset.inlineEditPlaceholder) {
        editor.placeholder = region.dataset.inlineEditPlaceholder;
    }
    editor.value = options.value ?? readRaw(region);

    const session = { region: region, key: keyOf(region), editor: editor };
    sessions.set(region, session);
    region.classList.add("is-inline-editing");
    if (shown) {
        shown.hidden = true;
        shown.after(editor);
    } else {
        region.append(editor);
    }

    editor.addEventListener("input", () => grow(editor));
    editor.addEventListener("keydown", (event) => onEditorKey(event, session));
    editor.addEventListener("blur", () => {
        // Switching windows keeps the editor; it gets focus back on return.
        if (session.detached || !document.hasFocus()) {
            return;
        }
        commit(session, false);
    });

    // Lets the page reveal a region it has folded away before it gets focus.
    region.dispatchEvent(new CustomEvent("inline-edit:opened", { bubbles: true }));
    grow(editor);
    if (options.error) {
        showError(region, editor, options.error);
    }
    if (options.focus !== false) {
        editor.focus();
        if (options.select) {
            editor.select();
        } else if (options.selection) {
            editor.setSelectionRange(options.selection[0], options.selection[1]);
        } else {
            editor.setSelectionRange(editor.value.length, editor.value.length);
        }
        // An auto-grown textarea may reach below the screen.
        editor.scrollIntoView({ block: "nearest" });
    }
    return session;
}

function close(session, refocus) {
    const region = session.region;
    sessions.delete(region);
    session.detached = true;
    clearError(region, session.editor);
    session.editor.remove();
    region.classList.remove("is-inline-editing");
    const shown = display(region);
    if (shown) {
        shown.hidden = false;
    }
    if (refocus) {
        region.focus();
    }
}

function onEditorKey(event, session) {
    // Keys typed into the editor belong to it, not to page shortcuts.
    event.stopPropagation();
    if (event.key === "Escape") {
        event.preventDefault();
        if (!session.saving) {
            close(session, true);
        }
    } else if (
        event.key === "Enter" &&
        (event.ctrlKey || event.metaKey || session.editor.tagName === "INPUT")
    ) {
        event.preventDefault();
        commit(session, true);
    }
}

function commit(session, refocus) {
    if (session.saving) {
        return;
    }
    const region = session.region;
    const editor = session.editor;
    const value = editor.tagName === "INPUT" ? editor.value.trim() : editor.value;
    if (value === readRaw(region)) {
        close(session, refocus);
        return;
    }
    session.saving = true;
    editor.readOnly = true;
    setStatus(region, "saving");

    const body = new FormData();
    body.append("field", region.dataset.inlineEditField);
    body.append("value", value);
    post(region.dataset.inlineEditUrl, body)
        .then((data) => {
            const live = liveRegion(region, session.key);
            if (!live) {
                return;
            }
            // A swap may have reopened the field in its new region.
            const current = sessions.get(live);
            if (current && current !== session) {
                if (current.editor.value === value) {
                    close(current, false);
                }
            } else if (current === session) {
                close(session, refocus && document.activeElement === editor);
            }
            saved(live, data);
        })
        .catch((error) => {
            const live = liveRegion(region, session.key);
            session.saving = false;
            editor.readOnly = false;
            if (!live) {
                return;
            }
            setStatus(live, null);
            const current =
                sessions.get(live) || open(live, { value: value, focus: refocus });
            showError(live, current.editor, error.message);
            if (refocus) {
                current.editor.focus();
            }
        });
}

// Auto regions: a select, multi-select or file input saved on change --------

function controlOf(region) {
    return region.querySelector("select, input, textarea");
}

function controlValue(control) {
    if (control.type === "file") {
        return null;
    }
    if (control.multiple) {
        return Array.from(control.selectedOptions).map((option) => option.value);
    }
    return control.value;
}

function restoreControl(control, value) {
    if (control.type === "file") {
        control.value = "";
    } else if (control.multiple) {
        Array.from(control.options).forEach((option) => {
            option.selected = value.includes(option.value);
        });
    } else {
        control.value = value;
    }
}

function rememberControl(control) {
    if (control && control.type !== "file") {
        control.inlineEditBefore = controlValue(control);
    }
}

function saveAuto(region, control, clear) {
    const body = new FormData();
    body.append("field", region.dataset.inlineEditField);
    if (clear) {
        body.append("value", "");
    } else if (control.type === "file") {
        if (!control.files.length) {
            return;
        }
        body.append("value", control.files[0]);
    } else if (control.multiple) {
        controlValue(control).forEach((value) => body.append("value", value));
    } else {
        body.append("value", control.value);
    }
    if (control) {
        clearError(region, control);
    }
    setStatus(region, "saving");
    post(region.dataset.inlineEditUrl, body)
        .then((data) => {
            if (control) {
                if (control.type === "file") {
                    control.value = "";
                }
                rememberControl(control);
            }
            saved(region, data);
        })
        .catch((error) => {
            setStatus(region, null);
            if (control) {
                if (control.inlineEditBefore !== undefined || control.type === "file") {
                    restoreControl(control, control.inlineEditBefore);
                }
                showError(region, control, error.message);
            }
        });
}

// Event wiring ------------------------------------------------------------------

document.addEventListener("click", (event) => {
    const clear = event.target.closest("[data-inline-edit-clear]");
    if (clear) {
        const region = clear.closest("[data-inline-edit-auto]");
        if (region) {
            event.preventDefault();
            saveAuto(region, controlOf(region), true);
        }
        return;
    }
    const region = event.target.closest(TEXT_REGIONS);
    if (!region || sessions.has(region)) {
        return;
    }
    // Links and buttons in the rendered text keep working, and selecting
    // text to copy it does not start editing.
    if (event.target.closest("a, button, summary, input, textarea, select")) {
        return;
    }
    const selection = window.getSelection();
    if (selection && !selection.isCollapsed && region.contains(selection.anchorNode)) {
        return;
    }
    open(region);
});

document.addEventListener("keydown", (event) => {
    const region = event.target;
    if (
        !region.matches ||
        !region.matches(TEXT_REGIONS) ||
        sessions.has(region) ||
        (event.key !== "Enter" && event.key !== "F2") ||
        event.altKey ||
        event.ctrlKey ||
        event.metaKey
    ) {
        return;
    }
    event.preventDefault();
    open(region);
});

// Other scripts open a region with this event (detail: { select: true }).
document.addEventListener("inline-edit:open", (event) => {
    const region = event.target.closest && event.target.closest(TEXT_REGIONS);
    if (region) {
        open(region, event.detail || {});
    }
});

document.addEventListener("focusin", (event) => {
    if (event.target.closest && event.target.closest("[data-inline-edit-auto]")) {
        rememberControl(event.target);
    }
});

document.addEventListener("change", (event) => {
    const region = event.target.closest && event.target.closest("[data-inline-edit-auto]");
    if (region && event.target.matches("select, input, textarea")) {
        saveAuto(region, event.target, false);
    }
});

// An htmx swap that replaces an open editor would drop what was typed: keep
// each open editor (and a focused or just-saved region) and restore it in
// the new content once it has settled.
document.addEventListener("htmx:beforeSwap", (event) => {
    const target = event.detail.target;
    if (!target || event.detail.shouldSwap === false) {
        return;
    }
    sessions.forEach((session) => {
        if (!target.contains(session.region)) {
            return;
        }
        const feedbackElement = session.region.querySelector(".inline-edit-feedback");
        carried.push({
            key: session.key,
            old: session.region,
            value: session.editor.value,
            selection: [session.editor.selectionStart, session.editor.selectionEnd],
            focus: document.activeElement === session.editor,
            error: feedbackElement ? feedbackElement.textContent : "",
            session: session,
        });
        session.detached = true;
    });
    target.querySelectorAll("[data-inline-edit]").forEach((region) => {
        if (sessions.has(region)) {
            return;
        }
        const focused = document.activeElement === region;
        const wasSaved = region.classList.contains("is-inline-saved");
        if (focused || wasSaved) {
            carried.push({ key: keyOf(region), old: region, focus: focused, saved: wasSaved });
        }
    });
});

document.addEventListener("htmx:afterSettle", (event) => {
    prepare(event.detail.elt);
    const pending = carried;
    carried = [];
    pending.forEach((state) => {
        if (state.old.isConnected) {
            // The swap did not happen; the old region is still in place.
            if (state.session) {
                state.session.detached = false;
            }
            return;
        }
        if (state.session) {
            sessions.delete(state.old);
        }
        const region = findRegion(state.key);
        if (!region) {
            return;
        }
        if (state.session) {
            open(region, {
                value: state.value,
                selection: state.selection,
                focus: state.focus,
                error: state.error,
            });
            return;
        }
        if (state.saved) {
            setStatus(region, "saved");
        }
        if (state.focus) {
            region.focus();
        }
    });
});

document.addEventListener("htmx:load", (event) => prepare(event.detail.elt));
document.addEventListener("DOMContentLoaded", () => prepare(document));
