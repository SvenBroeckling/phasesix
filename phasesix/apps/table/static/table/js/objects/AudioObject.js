// @ts-check
import { t } from "../i18n.js";
import { icon } from "./icons.js";
import { MediaObject } from "./MediaObject.js";

/** A compact player card; the `<audio>` element itself is invisible. */
export class AudioObject extends MediaObject {
  createMedia() {
    return document.createElement("audio");
  }

  /**
   * @param {HTMLMediaElement} media
   * @param {HTMLElement} controls
   */
  layout(media, controls) {
    this.content.classList.add("table-audio");
    const header = document.createElement("div");
    header.className = "table-audio__header";
    const symbol = document.createElement("span");
    symbol.className = "table-audio__icon";
    symbol.append(icon("music"));
    this.titleElement = document.createElement("span");
    this.titleElement.className = "table-audio__title";
    header.append(symbol, this.titleElement);
    this.content.append(media, header, controls);
  }

  renderContent() {
    super.renderContent();
    if (this.titleElement) this.titleElement.textContent = this.data.name || t("media.untitled");
  }

  get minSize() {
    return 64;
  }
}
