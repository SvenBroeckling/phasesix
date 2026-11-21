// @ts-check
import { t } from "../i18n.js";
import { round2 } from "../math.js";
import { isLabel, NOTE_SIZES, readNoteLook } from "./noteStyles.js";
import { TableObject } from "./TableObject.js";

/** A text label's box is never lower than this (world px), even for one small line. */
const LABEL_MIN_HEIGHT = 12;

/**
 * A note. `data.text` holds the text, `data.color` an optional paper colour (sticky notes and
 * index cards), `data.style`, `data.font`, `data.size`, `data.align` and `data.ink` its look (see
 * noteStyles.js).
 * The text is Markdown: the note shows `html`, which the server renders and cleans. Without it
 * (offline, or while a change is on its way) the note shows the plain text.
 * Double click starts editing the plain text; the change is reported with a bubbling
 * `table-object-edit` event whose detail is the patch, so the table can send it.
 *
 * A text label (style `label`) has no paper: only its outlined text takes clicks, so a wide box
 * never covers the map around it, and its height follows the text (`labelFit`, which the table
 * sends after the user's own changes). An empty one shows a placeholder to whoever may write in
 * it; editing that ends with no text reports `table-label-empty`, and the table removes it.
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
    const html = this.data.html;
    if (html) text.innerHTML = html;
    else text.textContent = this.data.data.text || "";
    text.classList.toggle("is-markup", !!html);
    const look = readNoteLook(this.data.data);
    const label = isLabel(this.data.data);
    this.element.classList.toggle("is-label", label);
    this.content.classList.toggle("is-editable", this.viewer.canEditContent);
    this.content.dataset.noteStyle = look.style;
    this.content.dataset.noteFont = look.font;
    this.content.dataset.noteAlign = look.align;
    if (label) this.content.dataset.noteInk = look.ink;
    else delete this.content.dataset.noteInk;
    /** @type {HTMLElement} */ (text).dataset.placeholder = label ? t("note.labelPlaceholder") : "";
    this.content.style.setProperty("--note-size", `${NOTE_SIZES[look.size].px}px`);
    /** @type {HTMLElement} */ (text).style.textAlign = look.align === "left" ? "" : look.align;
    if (look.color) this.content.style.setProperty("--note-color", look.color);
    else this.content.style.removeProperty("--note-color");
  }

  /** @param {import("../types.js").ObjectPatch} patch */
  applyPatch(patch) {
    // The server's html belongs to the old text; its upsert brings the new one.
    if (patch.data && "text" in patch.data && !("html" in patch)) delete this.data.html;
    super.applyPatch(patch);
  }

  startEditing() {
    /** @type {HTMLElement | null} */
    const text = this.content.querySelector(".table-note__text");
    if (!text || this.editing) return;
    this.editing = true;
    this.element.classList.add("is-editing");
    text.classList.remove("is-markup");
    text.textContent = this.data.data.text || "";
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
      if (isLabel(this.data.data) && !value.trim()) {
        this.renderContent();
        // A new label left without text shows nothing: the table removes it. One that had text
        // keeps it (the table has no undo; deleting is the Delete key's job).
        if (!(this.data.data.text || "").trim()) {
          this.element.dispatchEvent(new CustomEvent("table-label-empty", { bubbles: true, detail: { id: this.id } }));
        }
        return;
      }
      if (value !== (this.data.data.text || "")) this.emitEdit({ data: { text: value } });
      // Unchanged, or not taken yet: show the rendered text again.
      this.renderContent();
    };
    text.addEventListener("keydown", onKey);
    text.addEventListener("blur", finish, { once: true });
  }

  /**
   * For a text label whose box is not as high as its text, the patch that makes it so, keeping
   * the box's centre (the text stays where it is, rotated or not). Null for a paper or when it
   * fits (to 2 px, so browsers that measure a pixel apart leave it be); undefined while editing
   * or when the text is not laid out (off screen).
   * @returns {{y: number, height: number} | null | undefined}
   */
  labelFit() {
    if (!isLabel(this.data.data)) return null;
    /** @type {HTMLElement | null} */
    const text = this.content.querySelector(".table-note__text");
    if (this.editing || !text?.isConnected || !text.offsetHeight) return undefined;
    const needed = Math.max(LABEL_MIN_HEIGHT, Math.ceil(text.offsetHeight));
    const { y, height } = this.data;
    if (Math.abs(needed - height) < 2) return null;
    return { y: round2(y + (height - needed) / 2), height: needed };
  }

  get minSize() {
    return isLabel(this.data.data) ? LABEL_MIN_HEIGHT : 48;
  }
}
