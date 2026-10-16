// @ts-check
import { t } from "../i18n.js";
import { DEFAULT_SCENE_BACKGROUND } from "./scene.js";
import { TableObject } from "./TableObject.js";

/**
 * A scene: a titled frame with a background colour (`data.background`) and optionally a
 * background image (its own file, `url`). It lies beneath everything on the table, and moving
 * it carries the objects inside it along (see scene.js). Only the title bar takes pointer
 * input; the area itself lets clicks through to the table and the objects on it.
 */
export class SceneObject extends TableObject {
  renderContent() {
    this.content.classList.add("table-scene");
    const background = this.data.data.background || DEFAULT_SCENE_BACKGROUND;
    this.content.style.setProperty("--scene-color", background);

    const url = this.data.url;
    /** @type {HTMLImageElement | null} */
    let img = this.content.querySelector(".table-scene__image");
    if (!url) {
      img?.remove();
    } else {
      if (!img) {
        img = document.createElement("img");
        img.className = "table-scene__image";
        img.draggable = false;
        img.decoding = "async";
        img.alt = "";
        this.content.prepend(img);
      }
      if (img.getAttribute("src") !== url) img.src = url;
    }

    /** @type {HTMLElement | null} */
    let title = this.element.querySelector(":scope > .table-scene__title");
    if (!title) {
      title = document.createElement("div");
      title.className = "table-scene__title";
      this.element.append(title);
    }
    // Never empty: the title is the scene's grab handle.
    title.textContent = this.data.name || t("scene.title");
  }

  get minSize() {
    return 64;
  }
}
