// Yearly WrapUp: reveal chapters on scroll, count hero numbers up, share the page.
// The page is complete without this script: chapters are visible and numbers show their final value.

const wrapup = document.querySelector("[data-wrapup]");

const COUNT_DURATION = 1200;

const countUp = (element) => {
    const target = Number(element.dataset.wrapupCount);
    const finalText = element.textContent;
    if (!Number.isFinite(target) || target <= 0) {
        return;
    }

    // Intermediate values follow the server's formatting: grouped digits only when the final text has them.
    const grouped = /\D/.test(finalText.trim());
    const format = grouped
        ? new Intl.NumberFormat(document.documentElement.lang || undefined).format
        : String;

    const start = performance.now();
    const step = (now) => {
        const progress = Math.min(1, (now - start) / COUNT_DURATION);
        const eased = 1 - Math.pow(1 - progress, 3);
        if (progress < 1) {
            element.textContent = format(Math.round(target * eased));
            window.requestAnimationFrame(step);
        } else {
            element.textContent = finalText;
        }
    };
    element.textContent = "0";
    window.requestAnimationFrame(step);
};

const enableReveal = () => {
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reducedMotion || !("IntersectionObserver" in window)) {
        return;
    }

    const observer = new IntersectionObserver(
        (entries) => {
            entries.forEach((entry) => {
                if (!entry.isIntersecting) {
                    return;
                }
                entry.target.classList.add("is-visible");
                entry.target.querySelectorAll("[data-wrapup-count]").forEach(countUp);
                observer.unobserve(entry.target);
            });
        },
        // Any overlap with the viewport minus its bottom 15 % reveals a chapter. A share of the chapter
        // (threshold > 0) would never be reached by a chapter many screens tall, which then stayed invisible.
        { threshold: 0, rootMargin: "0px 0px -15% 0px" },
    );

    wrapup.querySelectorAll("[data-wrapup-chapter]").forEach((chapter) => observer.observe(chapter));
    wrapup.classList.add("is-enhanced");
};

const copyWithTextarea = (text) => {
    const textArea = document.createElement("textarea");
    textArea.value = text;
    textArea.setAttribute("readonly", "");
    textArea.className = "visually-hidden";
    document.body.appendChild(textArea);
    textArea.select();
    try {
        return document.execCommand("copy");
    } catch {
        return false;
    } finally {
        textArea.remove();
    }
};

const copyLink = async (url) => {
    if (navigator.clipboard && window.isSecureContext) {
        try {
            await navigator.clipboard.writeText(url);
            return true;
        } catch {
            // Fall through to the textarea fallback.
        }
    }
    return copyWithTextarea(url);
};

const enableShare = () => {
    const button = wrapup.querySelector("[data-wrapup-share]");
    if (!button) {
        return;
    }
    const status = wrapup.querySelector("[data-wrapup-share-status]");
    const { shareUrl, shareTitle, copiedMessage, failedMessage } = button.dataset;

    button.addEventListener("click", async () => {
        status.textContent = "";
        if (navigator.share) {
            try {
                await navigator.share({ title: shareTitle, url: shareUrl });
                return;
            } catch (error) {
                if (error.name === "AbortError") {
                    return;
                }
            }
        }
        status.textContent = (await copyLink(shareUrl)) ? copiedMessage : failedMessage;
    });
    button.hidden = false;
};

if (wrapup) {
    enableReveal();
    enableShare();
}
