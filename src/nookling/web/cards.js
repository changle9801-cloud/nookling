// A card's picture in 扩展 (tool-cards.md, 5; pages.md, 5): the one uploaded or brought along, else the first
// letter of its name on a colour of its own; and the buttons that change it, for what is opened on the right.

import { t } from "/static/i18n.js";
import { h } from "/static/ui.js";

// A colour of its own for each name, for the letter drawn when there is no picture.
function hue(name) {
  let n = 0;
  for (const ch of name) n = (n * 31 + ch.codePointAt(0)) % 360;
  return n;
}

export function cover(art, name) {
  const first = Array.from(name.trim())[0] || "?";
  const h1 = hue(name);
  return h("div", { class: "card-cover" }, art
    ? h("img", { src: art, alt: "", loading: "lazy", draggable: "false" })
    : h("div", { class: "card-letter", style: `background: linear-gradient(135deg, hsl(${h1} 55% 62%), hsl(${(h1 + 40) % 360} 50% 48%))` }, first));
}

// custom: the picture is the owner's own upload, so it can be taken off.
export function artButtons({ art, custom, onArt, onArtRemove }) {
  const fileIn = h("input", { type: "file", accept: "image/png,image/jpeg,image/webp", hidden: true,
    onchange: () => { const file = fileIn.files[0]; fileIn.value = ""; if (file) onArt(file); } });
  return h("div", { class: "row-buttons" }, fileIn,
    h("button", { type: "button", onclick: () => fileIn.click() }, `🖼️ ${art ? t("ext.art.change") : t("ext.art.upload")}`),
    custom && onArtRemove ? h("button", { type: "button", onclick: onArtRemove }, t("ext.art.remove")) : null);
}
