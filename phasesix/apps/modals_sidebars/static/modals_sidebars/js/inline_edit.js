import { dispatch } from "./common.js";

// Inline editing: a [data-inline-edit] region shows a rendered value and turns
// into an editor for its raw value on click (or Enter/F2). The text saves
// itself a moment after typing stops; blur and Ctrl+Enter save at once and
// close the editor, Escape restores the text it was opened with. Regions with
// data-inline-edit-auto hold their own control and save on change. See
// modals_sidebars.md.

const SAVED_MS = 1600;
const AUTOSAVE_MS = 1000;
const TEXT_REGIONS = "[data-inline-edit]:not([data-inline-edit-auto])";

// Open editors are tracked per region. An htmx swap that replaces a region
// moves its editor (and session) into the new region with the same url and
// field.
const sessions = new Map();
let carried = [];

const labels = (() => {
    const fallback = {
        dirty: "Unsaved changes…",
        saving: "Saving…",
        saved: "Saved",
        failed: "Not saved",
        hint: "Saves automatically · Esc restores the previous text",
    };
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

// Corner status of a closed region: a spinner while saving, then a short tick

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

// Errors of auto regions ----------------------------------------------------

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

async function post(url, body, keepalive = false) {
    const response = await fetch(url, {
        method: "POST",
        body: body,
        headers: { "X-CSRFToken": csrfToken() },
        // A save started while the page is closing still reaches the server.
        keepalive: keepalive,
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

// The display is hidden while its editor is open, so a save may update it.
function applyData(region, data) {
    if (data.html !== undefined && display(region)) {
        display(region).innerHTML = data.html;
    }
    if (typeof data.value === "string") {
        writeRaw(region, data.value);
    }
}

function announceSaved(region, data) {
    region.dispatchEvent(
        new CustomEvent("inline-edit:saved", {
            bubbles: true,
            detail: { field: region.dataset.inlineEditField, data: data },
        }),
    );
    dispatch(region.dataset.inlineEditEventAfter);
}

// Text regions --------------------------------------------------------------
//
// A session belongs to one open editor: ``original`` is the text it was
// opened with (Escape returns to it), ``saved`` what the server holds now.
// Saves of one field never overlap: typing during a save queues exactly one
// follow-up save with the latest text.

function grow(editor) {
    if (editor.tagName !== "TEXTAREA") {
        return;
    }
    editor.style.height = "auto";
    editor.style.height =
        editor.scrollHeight + editor.offsetHeight - editor.clientHeight + "px";
}

const valueOf = (session) =>
    session.editor.tagName === "INPUT"
        ? session.editor.value.trim()
        : session.editor.value;

// The line below the editor: unsaved, saving, saved, the hint, or an error,
// which stays until the next successful save.
function setLine(session, state) {
    clearTimeout(session.lineTimer);
    if (session.error && state !== "error") {
        return;
    }
    const line = session.line;
    line.className = "inline-edit-line is-" + state;
    session.editor.classList.toggle("is-invalid", state === "error");
    line.textContent = state === "error" ? session.error : labels[state];
    if (state === "saved") {
        session.lineTimer = setTimeout(() => setLine(session, "hint"), SAVED_MS);
    }
}

function open(region, options = {}) {
    if (sessions.has(region)) {
        return sessions.get(region);
    }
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
    const original = readRaw(region);
    editor.value = original;

    const line = document.createElement("div");
    line.setAttribute("aria-live", "polite");
    line.id = "inline-edit-line-" + Math.random().toString(36).slice(2);
    editor.setAttribute("aria-describedby", line.id);

    const session = {
        region: region,
        key: keyOf(region),
        editor: editor,
        line: line,
        original: original,
        saved: original,
        data: null,
        error: null,
        timer: null,
        inflight: null,
        queued: false,
    };
    sessions.set(region, session);
    setStatus(region, null);
    attach(session, region);

    editor.addEventListener("input", () => {
        grow(editor);
        schedule(session);
    });
    editor.addEventListener("keydown", (event) => onEditorKey(event, session));
    editor.addEventListener("blur", () => {
        // Switching windows keeps the editor; it gets focus back on return.
        if (session.moving || session.closed || !document.hasFocus()) {
            return;
        }
        finish(session, false);
    });

    setLine(session, "hint");
    grow(editor);
    if (options.focus !== false) {
        editor.focus();
        if (options.select) {
            editor.select();
        } else {
            editor.setSelectionRange(editor.value.length, editor.value.length);
        }
        // An auto-grown textarea may reach below the screen.
        editor.scrollIntoView({ block: "nearest" });
    }
    return session;
}

// Puts the session's editor into a region: when it opens, and after a swap.
function attach(session, region) {
    const shown = display(region);
    region.classList.add("is-inline-editing");
    if (shown) {
        shown.hidden = true;
        shown.after(session.editor, session.line);
    } else {
        region.append(session.editor, session.line);
    }
    // Lets the page reveal a region it has folded away before it gets focus.
    region.dispatchEvent(new CustomEvent("inline-edit:opened", { bubbles: true }));
}

function close(session, refocus) {
    const region = session.region;
    clearTimeout(session.timer);
    clearTimeout(session.lineTimer);
    session.closed = true;
    sessions.delete(region);
    session.editor.remove();
    session.line.remove();
    region.classList.remove("is-inline-editing");
    const shown = display(region);
    if (shown) {
        shown.hidden = false;
    }
    if (session.data) {
        applyData(region, session.data);
    }
    region.dispatchEvent(new CustomEvent("inline-edit:closed", { bubbles: true }));
    if (refocus) {
        region.focus();
    }
}

function schedule(session) {
    clearTimeout(session.timer);
    session.timer = null;
    if (valueOf(session) === session.saved && !session.inflight) {
        setLine(session, session.error ? "error" : "hint");
        return;
    }
    setLine(session, "dirty");
    session.timer = setTimeout(() => save(session), AUTOSAVE_MS);
}

// Saves the editor's text unless the server already has it. Resolves to
// true once the latest text is saved, false after an error.
function save(session, keepalive = false) {
    clearTimeout(session.timer);
    session.timer = null;
    if (session.inflight) {
        session.queued = true;
        return session.inflight;
    }
    const value = valueOf(session);
    if (value === session.saved) {
        return Promise.resolve(!session.error);
    }
    const region = session.region;
    setLine(session, "saving");
    const body = new FormData();
    body.append("field", region.dataset.inlineEditField);
    body.append("value", value);
    session.inflight = post(region.dataset.inlineEditUrl, body, keepalive)
        .then((data) => {
            session.saved = value;
            session.data = data;
            session.error = null;
            // The region may have been replaced by a swap meanwhile.
            applyData(session.region, data);
            announceSaved(session.region, data);
            return true;
        })
        .catch((error) => {
            session.error = error.message;
            setLine(session, "error");
            return false;
        })
        .then((ok) => {
            session.inflight = null;
            if (session.queued) {
                session.queued = false;
                return save(session, keepalive);
            }
            if (ok && !session.closed) {
                setLine(session, valueOf(session) === session.saved ? "saved" : "dirty");
            }
            return ok;
        });
    return session.inflight;
}

// Blur and Ctrl+Enter: save now, then close unless typing went on meanwhile.
function finish(session, refocus) {
    const hadChanges = valueOf(session) !== session.saved || Boolean(session.inflight);
    save(session).then((ok) => {
        if (!ok || session.closed || valueOf(session) !== session.saved) {
            return;
        }
        // A blurred editor that got focus back stays open.
        if (!refocus && document.activeElement === session.editor) {
            return;
        }
        close(session, refocus);
        if (hadChanges) {
            setStatus(session.region, "saved");
        }
    });
}

// Escape: back to the text the editor was opened with, saved again if an
// autosave changed it meanwhile.
function restore(session) {
    session.editor.value = session.original;
    grow(session.editor);
    session.error = null;
    save(session).then((ok) => {
        if (ok && !session.closed) {
            close(session, true);
        }
    });
}

function onEditorKey(event, session) {
    // Keys typed into the editor belong to it, not to page shortcuts.
    event.stopPropagation();
    if (event.key === "Escape") {
        event.preventDefault();
        restore(session);
    } else if (
        event.key === "Enter" &&
        (event.ctrlKey || event.metaKey || session.editor.tagName === "INPUT")
    ) {
        event.preventDefault();
        finish(session, true);
    }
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
            applyData(region, data);
            setStatus(region, "saved");
            announceSaved(region, data);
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

// Hiding or leaving the page saves what is still waiting for its autosave.
function flushAll() {
    sessions.forEach((session) => {
        if (session.timer || valueOf(session) !== session.saved) {
            save(session, true);
        }
    });
}

document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") {
        flushAll();
    }
});
window.addEventListener("pagehide", flushAll);

// An htmx swap that replaces an open editor would drop what is typed. The
// editor element itself, with its text, caret and pending saves, moves into
// the new region right after the swap (in the same task, so no keystroke is
// lost). A focused region and a fresh tick are restored the same way.
document.addEventListener("htmx:beforeSwap", (event) => {
    const target = event.detail.target;
    if (!target || event.detail.shouldSwap === false) {
        return;
    }
    sessions.forEach((session) => {
        if (!target.contains(session.region)) {
            return;
        }
        carried.push({
            key: session.key,
            old: session.region,
            session: session,
            selection: [session.editor.selectionStart, session.editor.selectionEnd],
            focus: document.activeElement === session.editor,
        });
        session.moving = true;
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

function restoreCarried() {
    const pending = carried;
    carried = [];
    pending.forEach((state) => {
        const session = state.session;
        if (state.old.isConnected) {
            // The swap did not happen; the old region is still in place.
            if (session) {
                session.moving = false;
            }
            return;
        }
        const region = findRegion(state.key);
        if (session) {
            sessions.delete(state.old);
            if (!region || sessions.has(region)) {
                // The field is gone from the page: save what was typed.
                session.closed = true;
                save(session);
                return;
            }
            session.region = region;
            sessions.set(region, session);
            if (session.data) {
                // The new region may have been rendered before the last save.
                applyData(region, session.data);
            }
            attach(session, region);
            session.moving = false;
            grow(session.editor);
            if (state.focus) {
                session.editor.focus();
                session.editor.setSelectionRange(state.selection[0], state.selection[1]);
            }
            return;
        }
        if (!region) {
            return;
        }
        if (state.saved) {
            setStatus(region, "saved");
        }
        if (state.focus) {
            region.focus();
        }
    });
}

document.addEventListener("htmx:afterSwap", restoreCarried);
document.addEventListener("htmx:afterSettle", (event) => {
    prepare(event.detail.elt);
    restoreCarried();
});

document.addEventListener("htmx:load", (event) => prepare(event.detail.elt));
document.addEventListener("DOMContentLoaded", () => prepare(document));
