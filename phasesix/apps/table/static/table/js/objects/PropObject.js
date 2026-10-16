// @ts-check
import { propLibrary } from "../props/library.js";
import { TableObject } from "./TableObject.js";

/**
 * A 3D prop (`kind: "prop"`): an invisible box for hit-testing, selection, the transformer and
 * the context menu. `PropLayer` draws its mesh and light, following the box. A prop the table
 * does not know (deleted from the library) shows as a placeholder, like unknown kinds.
 */
export class PropObject extends TableObject {
  renderContent() {
    const content = this.content;
    const def = propLibrary.get(this.data.data.prop);
    content.classList.add("table-prop");
    content.classList.toggle("table-fallback", !def);
    content.replaceChildren();
    if (def) {
      this.element.title = def.name;
      return;
    }
    const kind = document.createElement("span");
    kind.className = "table-fallback__kind";
    kind.textContent = this.data.kind;
    const name = document.createElement("span");
    name.className = "table-fallback__name";
    name.textContent = this.data.name || String(this.data.data.prop || "");
    content.append(kind, name);
  }

  get minSize() {
    return 12;
  }
}
