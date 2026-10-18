// @ts-check
import { NOTE_SIZES, readNoteLook } from "./noteStyles.js";
import { TableObject } from "./TableObject.js";

/**
 * A note. `data.text` holds the text, `data.color` an optional paper colour (sticky notes and
 * index cards), `data.style`, `data.font`, `data.size` and `data.align` its look (see
 * noteStyles.js).
 * Double click starts editing; the change is reported with a bubbling `table-object-edit` event
 * whose detail is the patch, so the table can send it.
 */
export class NoteObject extends TableObject {
  /** @param {import("../types.js").ObjectData} data */
  constructor(data) {
    super(data);
    this.editing = false;
    this.element.addEventListener("dblclick", (event) => {
      if (!this.viewer.canEditContent) return;
      event.stopPropagation();
      this.startEditing();
    });
  }

  renderContent() {
    if (this.editing) return;
    let text = this.content.querySelector(".table-note__text");
    if (!text) {
      this.content.classList.add("table-note");
      text = document.createElement("div");
      text.className = "table-note__text";
      this.content.append(text);
    }
    text.textContent = this.data.data.text || "";
    const look = readNoteLook(this.data.data);
    this.content.dataset.noteStyle = look.style;
    this.content.dataset.noteFont = look.font;
    this.content.style.setProperty("--note-size", `${NOTE_SIZES[look.size].px}px`);
    /** @type {HTMLElement} */ (text).style.textAlign = look.align === "left" ? "" : look.align;
    const color = this.data.data.color;
    if (color) this.content.style.setProperty("--note-color", color);
    else this.content.style.removeProperty("--note-color");
  }

  startEditing() {
    /** @type {HTMLElement | null} */
    const text = this.content.querySelector(".table-note__text");
    if (!text || this.editing) return;
    this.editing = true;
    this.element.classList.add("is-editing");
    text.contentEditable = "plaintext-only";
    text.focus();
    const range = document.createRange();
    range.selectNodeContents(text);
    window.getSelection()?.removeAllRanges();
    window.getSelection()?.addRange(range);

    /** @param {KeyboardEvent} event */
    const onKey = (event) => {
      event.stopPropagation();
      if (event.key === "Escape") text.blur();
    };
    const finish = () => {
      text.removeEventListener("keydown", onKey);
      text.contentEditable = "false";
      this.editing = false;
      this.element.classList.remove("is-editing");
      const value = text.innerText.replace(/\n$/, "");
      if (value !== (this.data.data.text || "")) this.emitEdit({ data: { text: value } });
    };
    text.addEventListener("keydown", onKey);
    text.addEventListener("blur", finish, { once: true });
  }

  get minSize() {
    return 48;
  }
}
