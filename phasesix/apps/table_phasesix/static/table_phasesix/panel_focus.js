// @ts-check
/**
 * Loaded by the table's foe and pet panels (`table:foe_panel`, `table:pet_panel`). Their health
 * card reloads itself after Damage or Heal (`_panel_vitals.html`). action_trigger.js disables the
 * pressed button during its request, which drops the focus to the page, and the reload replaces
 * the button, so a keyboard user would start over from the top. A button marked
 * `data-panel-keep-focus` that was pressed gets the focus back once its replacement has settled;
 * if that one is disabled now (Heal at full health), the card's first enabled button gets it.
 * A reload nobody pressed for (the table's refresh after a change elsewhere) keeps the focus the
 * same way on the focused button of the card, so a keyboard user's place survives it.
 */
(() => {
  /** @type {string | null} */
  let pressedId = null;
  document.addEventListener(
    "click",
    (event) => {
      const target = /** @type {Element | null} */ (event.target);
      const button = target?.closest?.("[data-panel-keep-focus]");
      if (button instanceof HTMLElement && button.id) pressedId = button.id;
    },
    true,
  );
  document.addEventListener("htmx:beforeSwap", (event) => {
    if (pressedId) return;
    const card = event.target;
    const active = document.activeElement;
    if (!(card instanceof Element) || !(active instanceof HTMLElement) || !card.contains(active)) return;
    if (active.id && active.matches("[data-panel-keep-focus]")) pressedId = active.id;
  });
  document.addEventListener("htmx:afterSettle", () => {
    if (!pressedId) return;
    const pressed = document.getElementById(pressedId);
    pressedId = null;
    if (!pressed) return;
    // The user moved on during the reload: leave their focus where it is.
    const active = document.activeElement;
    if (active && active !== document.body && active !== pressed) return;
    const enabled = (/** @type {HTMLElement} */ el) => !(el instanceof HTMLButtonElement && el.disabled);
    const card = pressed.closest("[hx-get]");
    const next = enabled(pressed)
      ? pressed
      : /** @type {HTMLElement | null} */ (card?.querySelector("[data-panel-keep-focus]:not(:disabled)") ?? null);
    next?.focus();
  });
})();
