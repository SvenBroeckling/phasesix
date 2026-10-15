// @ts-check
import { MediaObject } from "./MediaObject.js";

/** A native `<video>` filling the object; the controls overlay shows on hover or when selected. */
export class VideoObject extends MediaObject {
  createMedia() {
    const video = document.createElement("video");
    video.playsInline = true;
    video.disablePictureInPicture = true;
    video.className = "table-video__media";
    return video;
  }

  /**
   * @param {HTMLMediaElement} media
   * @param {HTMLElement} controls
   */
  layout(media, controls) {
    this.content.classList.add("table-video");
    controls.classList.add("table-video__controls");
    this.content.append(media, controls);
  }
}
