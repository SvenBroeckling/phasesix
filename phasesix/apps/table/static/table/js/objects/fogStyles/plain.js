// @ts-check

/** @type {import("./index.js").FogStyle} */
export default {
  id: "plain",
  // The theme's panel colour darkened, like `.table-fog` before its first drawing.
  paint({ ctx, width, height, colors }) {
    ctx.fillStyle = `rgb(${colors.fog})`;
    ctx.fillRect(0, 0, width, height);
    ctx.fillStyle = `rgba(${colors.black}, 0.38)`;
    ctx.fillRect(0, 0, width, height);
  },
};
