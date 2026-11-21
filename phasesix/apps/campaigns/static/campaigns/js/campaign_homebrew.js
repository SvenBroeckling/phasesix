// The campaign's Homebrew tab (campaigns/fragments/homebrew.html), for its game master.
// An eye or "Show all" / "Hide all" answers with JSON ("homebrew-visibility-changed", see
// XhrHomebrewVisibilityView), then the tab is fetched again (refresh-campaign-homebrew). What the answer
// says beyond the new state (a player character still holds it, the scenes hide the foe too) is kept
// here and written onto the fresh card or section, and the focus goes back to the control the user
// pressed. A failed request shows its error on the card or section (campaign_feedback.js). The player
// preview switch keeps the focus across the re-render it causes.
(function () {
    "use strict";

    // What to show after the next refresh of the tab.
    let pending = null;

    function announce(message, assertive) {
        document.dispatchEvent(
            new CustomEvent("campaign-announce", { detail: { message: message, assertive: !!assertive } }),
        );
    }

    function controlKey(trigger) {
        if (trigger.dataset.homebrewEye) {
            return '[data-homebrew-eye="' + trigger.dataset.homebrewEye + '"]';
        }
        const group = trigger.closest("[data-homebrew-section-visibility]");
        if (group && trigger.dataset.homebrewAll) {
            return (
                '[data-homebrew-section-visibility="' +
                group.dataset.homebrewSectionVisibility +
                '"] [data-homebrew-all="' +
                trigger.dataset.homebrewAll +
                '"]'
            );
        }
        return null;
    }

    function showNote(note, text, isError) {
        if (!note) {
            return;
        }
        note.textContent = text;
        note.classList.toggle("is-error", !!isError);
        note.hidden = false;
    }

    document.addEventListener("homebrew-visibility-changed", function (event) {
        const data = event.detail && event.detail.data;
        const trigger = event.detail && event.detail.trigger;
        const home = trigger && trigger.closest(".campaign-homebrew");
        if (!data || !home) {
            return;
        }
        const type = data.object_type;
        const notes = {};
        let sectionNote = "";
        const spoken = [];
        if (data.objects) {
            // A whole section: why some stay shown, and the foes' scenes.
            data.objects.forEach(function (state) {
                if (state.message) {
                    notes[type + "-" + state.id] = state.message;
                }
            });
            const section = trigger.closest("[data-homebrew-section]");
            if (
                data.visible === false &&
                trigger.dataset.homebrewSceneNote &&
                section &&
                section.querySelector("[data-homebrew-in-scene]")
            ) {
                sectionNote = trigger.dataset.homebrewSceneNote;
                spoken.push(sectionNote);
            }
            const kept = Object.keys(notes).length;
            if (kept) {
                spoken.push(Object.values(notes)[0]);
            }
        } else {
            const parts = [];
            if (data.message) {
                parts.push(data.message);
            }
            if (!data.shown_to_players && trigger.dataset.homebrewSceneNote) {
                parts.push(trigger.dataset.homebrewSceneNote);
            }
            if (parts.length) {
                notes[type + "-" + data.id] = parts.join(" ");
            }
            spoken.push(
                data.shown_to_players ? home.dataset.homebrewAnnounceShown : home.dataset.homebrewAnnounceHidden,
            );
            spoken.push.apply(spoken, parts);
        }
        pending = { notes: notes, sectionType: type, sectionNote: sectionNote, focus: controlKey(trigger) };
        announce(spoken.filter(Boolean).join(" "));
    });

    // The player preview switch re-renders the tab with itself: keep the focus on it.
    let previewFocus = false;
    document.addEventListener("change", function (event) {
        if (event.target.matches && event.target.matches("[data-homebrew-preview]")) {
            previewFocus = true;
        }
    });

    // The tab came back: notes onto the fresh cards, focus back where it was.
    document.addEventListener("htmx:afterSettle", function (event) {
        if (previewFocus) {
            const target = event.detail && event.detail.target;
            const toggle = target && target.querySelector && target.querySelector("[data-homebrew-preview]");
            if (toggle) {
                previewFocus = false;
                toggle.focus({ preventScroll: true });
            }
        }
        if (!pending) {
            return;
        }
        const target = event.detail && event.detail.target;
        const home = target && target.querySelector && target.querySelector(".campaign-homebrew[data-homebrew-gm]");
        if (!home) {
            return;
        }
        const done = pending;
        pending = null;
        Object.keys(done.notes).forEach(function (key) {
            const entry = home.querySelector('[data-homebrew-entry="' + key + '"]');
            if (!entry) {
                return;
            }
            showNote(entry.querySelector("[data-homebrew-note]"), done.notes[key]);
            if (entry.dataset.homebrewShown === "true") {
                // Still shown after hiding: the note says why, the reason line would repeat it.
                const reason = entry.querySelector(".campaign-homebrew-reason");
                if (reason) {
                    reason.hidden = true;
                }
            }
        });
        if (done.sectionNote) {
            const section = home.querySelector('[data-homebrew-section="' + done.sectionType + '"]');
            showNote(section && section.querySelector("[data-homebrew-section-note]"), done.sectionNote);
        }
        const active = document.activeElement;
        if (done.focus && (!active || active === document.body || !document.contains(active))) {
            let control = home.querySelector(done.focus);
            if (control && control.disabled) {
                // "Show all" after showing everything: the other button of the pair.
                control = control.parentElement.querySelector("button:not(:disabled)");
            }
            const eye = done.focus.match(/data-homebrew-eye="([^"]+)"/);
            if (!control && eye) {
                // The eye became a locked mark (a player character holds it): its note takes the focus.
                const entry = home.querySelector('[data-homebrew-entry="' + eye[1] + '"]');
                const note = entry && entry.querySelector("[data-homebrew-note]:not([hidden])");
                control = note || (entry && entry.querySelector("button"));
            }
            if (control) {
                control.focus({ preventScroll: true });
            }
        }
    });

    // The refresh failed: what was kept for it must not land on a later one.
    function dropPending(event) {
        const target = event.detail && event.detail.elt;
        if (pending && target && target.closest && target.closest("#v-homebrew")) {
            pending = null;
        }
    }
    document.addEventListener("htmx:responseError", dropPending);
    document.addEventListener("htmx:sendError", dropPending);

    // A refused eye or "Show all" / "Hide all": the error where the game master is looking.
    document.addEventListener("campaign-action-error", function (event) {
        const detail = event.detail || {};
        const trigger = detail.trigger;
        const home = trigger && trigger.closest(".campaign-homebrew");
        if (!home) {
            return;
        }
        const entry = trigger.closest("[data-homebrew-entry]");
        const section = trigger.closest("[data-homebrew-section]");
        const note = entry
            ? entry.querySelector("[data-homebrew-note]")
            : section && section.querySelector("[data-homebrew-section-note]");
        if (!note) {
            return;
        }
        event.preventDefault();
        showNote(note, detail.message, true);
        setTimeout(function () {
            if (document.contains(trigger) && !trigger.disabled) {
                trigger.focus({ preventScroll: true });
            }
        });
    });
})();
