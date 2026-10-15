// @ts-check
import { TableObject } from "./TableObject.js";

/** Placeholder for kinds this client cannot display (yet): shows kind and name. */
export class FallbackObject extends TableObject {
  renderContent() {
    this.content.classList.add("table-fallback");
    this.content.replaceChildren();
    const kind = document.createElement("span");
    kind.className = "table-fallback__kind";
    kind.textContent = this.data.kind;
    this.content.append(kind);
    if (this.data.name) {
      const name = document.createElement("span");
      name.className = "table-fallback__name";
      name.textContent = this.data.name;
      this.content.append(name);
    }
  }
}
