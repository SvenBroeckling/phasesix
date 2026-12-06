// @ts-check
/**
 * The driver of a vehicle token's Fahren roll (`table_phasesix/panels/_vehicle_panel_body.html`): a character at
 * the table (Driving + the vehicle's handling, rolled as that character) or, with "no driver", a
 * free number of dice rolled as the vehicle's character. It keeps the roll button's `data-dice-*`
 * in step with the choice; `campaign_socket.js` sends the roll on click. The panel is reloaded
 * after every change (htmx), so the listeners sit on the document.
 */
(() => {
  /** @param {HTMLElement} box */
  function update(box) {
    const select = /** @type {HTMLSelectElement | null} */ (box.querySelector("[data-vehicle-driver-select]"));
    const free = /** @type {HTMLElement | null} */ (box.querySelector("[data-vehicle-driver-free]"));
    const diceInput = /** @type {HTMLInputElement | null} */ (box.querySelector("[data-vehicle-driver-dice]"));
    const button = /** @type {HTMLElement | null} */ (box.querySelector("[data-vehicle-driver-roll]"));
    const label = box.querySelector("[data-vehicle-driver-label]");
    if (!select || !button || !diceInput) return;
    const option = select.selectedOptions[0];
    const isFree = !option || option.hasAttribute("data-free");
    if (free) free.hidden = !isFree;
    const dice = isFree
      ? Math.min(Math.max(Number.parseInt(diceInput.value, 10) || 1, 1), 30)
      : Number(option.dataset.dice || 0);
    const character = isFree ? button.dataset.ownerCharacter : option.value;
    const header = isFree ? button.dataset.headerBase : `${button.dataset.headerBase} (${option.dataset.name})`;
    const values = { "dice-roll": `${dice}d6`, "dice-character": character, "dice-header": header };
    for (const [key, value] of Object.entries(values)) {
      button.setAttribute(`data-${key}`, String(value));
    }
    // campaign_socket.js reads them through jQuery's data cache.
    const jquery = /** @type {any} */ (window).jQuery;
    if (jquery) jquery(button).data(values);
    if (label) label.textContent = label.textContent?.replace(/^\d+/, String(dice)) ?? "";
  }

  for (const type of ["change", "input"]) {
    document.addEventListener(type, (event) => {
      const box = /** @type {HTMLElement | null} */ (
        event.target instanceof Element ? event.target.closest("[data-vehicle-driver]") : null
      );
      if (box) update(box);
    });
  }
})();
