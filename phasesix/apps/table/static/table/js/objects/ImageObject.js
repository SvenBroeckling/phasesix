// @ts-check
import { TableObject } from "./TableObject.js";

/** An uploaded image; also used for battlemaps until they get their own class. */
export class ImageObject extends TableObject {
  renderContent() {
    const url = this.data.url;
    /** @type {HTMLImageElement | null} */
    let img = this.content.querySelector("img");
    if (!url) {
      img?.remove();
      this.content.classList.add("is-missing");
      return;
    }
    this.content.classList.remove("is-missing");
    if (!img) {
      img = document.createElement("img");
      img.className = "table-object__image";
      img.draggable = false;
      img.decoding = "async";
      img.alt = "";
      this.content.append(img);
    }
    if (img.getAttribute("src") !== url) img.src = url;
    img.alt = this.data.name || "";
  }
}
