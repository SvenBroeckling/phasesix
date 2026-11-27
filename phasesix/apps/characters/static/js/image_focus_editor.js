document.addEventListener("DOMContentLoaded", () => {
    const modalElement = document.getElementById("image-focus-modal");
    if (!modalElement) return;

    const modal = new bootstrap.Modal(modalElement);
    const editor = modalElement.querySelector(".image-focus-editor");
    const image = editor ? editor.querySelector("img") : null;
    const marker = editor ? editor.querySelector(".image-focus-marker") : null;
    const save = modalElement.querySelector(".image-focus-save");
    if (!editor || !image || !marker || !save) return;

    let activeTarget = null;
    let x = 50;
    let y = 50;

    const positionMarker = () => {
        marker.style.left = `${image.offsetLeft + (image.clientWidth * x) / 100}px`;
        marker.style.top = `${image.offsetTop + (image.clientHeight * y) / 100}px`;
    };

    const openEditor = (target) => {
        activeTarget = target;
        x = Number(target.dataset.focalX || 50);
        y = Number(target.dataset.focalY || 50);
        image.src = target.dataset.focalSrc;
        positionMarker();
        modal.show();
    };

    const titleText = modalElement.querySelector(".modal-title")?.textContent?.trim() || "Adjust image focus";

    const attachTrigger = (target) => {
        if (target.dataset.focalTriggerAttached) return;
        target.dataset.focalTriggerAttached = "true";

        const trigger = document.createElement("button");
        trigger.type = "button";
        trigger.className = "image-focus-trigger";
        trigger.setAttribute("aria-label", titleText);
        trigger.setAttribute("title", titleText);
        trigger.innerHTML = '<i class="fas fa-crosshairs fa-fw" aria-hidden="true"></i>';

        trigger.addEventListener("click", (event) => {
            event.preventDefault();
            event.stopPropagation();
            openEditor(target);
        });

        const checkSize = () => {
            const w = target.clientWidth || target.width || 0;
            const h = target.clientHeight || target.height || 0;
            if ((w > 0 && w < 60) || (h > 0 && h < 60)) {
                trigger.classList.add("image-focus-trigger-sm");
            }
        };
        checkSize();
        if (target.tagName === "IMG" && !target.complete) {
            target.addEventListener("load", checkSize, { once: true });
        }

        const parent = target.parentElement;
        if (!parent) return;

        // If parent contains multiple focal editor targets, wrap target so each has its own context
        const siblingFocalTargets = Array.from(parent.children).filter(
            (el) => el === target || (el.matches && el.matches('[data-focal-editor="true"]'))
        );

        if (siblingFocalTargets.length > 1 && target.tagName === "IMG") {
            const wrapper = document.createElement("span");
            wrapper.className = "image-focus-wrapper has-focal-trigger d-inline-block position-relative";
            parent.insertBefore(wrapper, target);
            wrapper.appendChild(target);
            wrapper.appendChild(trigger);
        } else {
            const computed = window.getComputedStyle(parent);
            if (computed.position === "static") {
                parent.classList.add("has-focal-trigger");
            }
            parent.appendChild(trigger);
        }
    };

    const initTriggers = (root = document) => {
        root.querySelectorAll('[data-focal-editor="true"]').forEach(attachTrigger);
    };

    initTriggers();

    document.addEventListener("htmx:afterSwap", (event) => {
        initTriggers(event.detail?.target || document);
    });

    // Card lists load their tabs, search results and "Show more" pages later (searchable_object_card_list.js).
    document.addEventListener("object-cards:inserted", (event) => {
        initTriggers(event.detail?.container || event.target);
    });

    image.addEventListener("load", positionMarker);
    // The modal shows after its backdrop fades in: a quickly loaded image was measured hidden.
    modalElement.addEventListener("shown.bs.modal", positionMarker);

    editor.addEventListener("click", (event) => {
        const rect = image.getBoundingClientRect();
        if (
            event.clientX < rect.left ||
            event.clientX > rect.right ||
            event.clientY < rect.top ||
            event.clientY > rect.bottom
        ) return;
        x = Math.round(((event.clientX - rect.left) / rect.width) * 100);
        y = Math.round(((event.clientY - rect.top) / rect.height) * 100);
        positionMarker();
    });

    editor.addEventListener("keydown", (event) => {
        const movement = {
            ArrowLeft: [-1, 0],
            ArrowRight: [1, 0],
            ArrowUp: [0, -1],
            ArrowDown: [0, 1],
        }[event.key];
        if (!movement) return;
        event.preventDefault();
        x = Math.max(0, Math.min(100, x + movement[0]));
        y = Math.max(0, Math.min(100, y + movement[1]));
        positionMarker();
    });

    // Every rendering of the active picture on the page: the same object and image field.
    const renderingsOf = (target) => {
        const keys = ["focalApp", "focalModel", "focalPk", "focalField"];
        const selector = keys
            .map((key) => {
                const attribute = key.replace(/[A-Z]/g, (letter) => `-${letter.toLowerCase()}`);
                return `[data-${attribute}="${CSS.escape(target.dataset[key] || "")}"]`;
            })
            .join("");
        return Array.from(document.querySelectorAll(selector));
    };

    // A rendering cropped on the server names its source; the page asks for each source once.
    const sourceOf = (element) => {
        const source = element.dataset.focalSource;
        if (!source) return null;
        return element.dataset.focalUnset ? `${source} ${element.dataset.focalUnset}` : source;
    };

    // Show the saved focal point on a rendering without reloading the page.
    const updateRendering = (element, saved, urls) => {
        const position = `${saved.x}% ${saved.y}%`;
        const url = urls[sourceOf(element)];
        if (url) {
            if (element.tagName === "IMG") {
                element.removeAttribute("srcset");
                element.src = url;
            } else {
                element.style.backgroundImage = `url(${JSON.stringify(url)})`;
            }
        }
        if (element.style.objectPosition) element.style.objectPosition = position;
        if (element.style.backgroundPosition) element.style.backgroundPosition = position;
        if (element.dataset.focalEditor) {
            // The editor starts where the picture is cropped: the unset crop while it's the default.
            const unset = element.dataset.focalUnset;
            const [x, y] =
                unset && saved.x === 50 && saved.y === 50
                    ? unset.split(" ").map((value) => parseInt(value, 10))
                    : [saved.x, saved.y];
            element.dataset.focalX = x;
            element.dataset.focalY = y;
        }
    };

    const showError = () => {
        if (typeof Toast === "undefined") return;
        Toast.create({
            title: modalElement.dataset.errorTitle || "Image focus not saved",
            message: modalElement.dataset.errorMessage || "Please try again.",
            status: TOAST_STATUS.DANGER,
            timeout: 5000,
        });
    };

    save.addEventListener("click", async () => {
        if (!activeTarget || save.disabled) return;
        const target = activeTarget;
        const renderings = renderingsOf(target);
        const body = new URLSearchParams({
            app_label: target.dataset.focalApp,
            model: target.dataset.focalModel,
            pk: target.dataset.focalPk,
            field_name: target.dataset.focalField,
            x,
            y,
        });
        new Set(renderings.map(sourceOf).filter(Boolean)).forEach((source) => body.append("source", source));
        save.disabled = true;
        try {
            const response = await fetch(document.body.dataset.focalUpdateUrl, {
                method: "POST",
                headers: {
                    "X-CSRFToken": document.body.dataset.csrfToken,
                    "Content-Type": "application/x-www-form-urlencoded",
                },
                body,
            });
            if (!response.ok) throw new Error(`Focal point not saved: ${response.status}`);
            const saved = await response.json();
            renderings.forEach((element) => updateRendering(element, saved, saved.sources || {}));
            modal.hide();
        } catch (error) {
            console.error(error);
            showError();
        } finally {
            save.disabled = false;
        }
    });
});
