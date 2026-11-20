// What the light and the garden look like at a moment (nothing here draws, and nothing here costs anything): the
// sun, moon and sky by the time of day, the trees, grass, snow and what falls through the air by the time of year.
// The days are longer in summer. All worked out from the date; the page draws it (house3d.js).

const DAY_MS = 86400000;
const hex = (s) => [1, 3, 5].map((i) => parseInt(s.slice(i, i + 2), 16));
const lerp = (a, b, f) => a + (b - a) * f;

export function mix(a, b, f) {
  const [x, y] = [hex(a), hex(b)];
  return `#${x.map((v, i) => Math.round(lerp(v, y[i], f)).toString(16).padStart(2, "0")).join("")}`;
}

// Every field of two looks, part of the way from one to the other: colours, numbers, lists of colours.
function between(a, b, f) {
  const out = {};
  for (const k of Object.keys(a)) {
    if (typeof a[k] === "number") out[k] = lerp(a[k], b[k], f);
    else if (Array.isArray(a[k])) out[k] = a[k].map((c, i) => mix(c, b[k][i], f));
    else out[k] = mix(a[k], b[k], f);
  }
  return out;
}

function dayOfYear(date) {
  return Math.floor((Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()) - Date.UTC(date.getFullYear(), 0, 0)) / DAY_MS);
}

// ---- the time of day ----

export const DAY = { sun: "#fff0d6", power: 2.3, sky: "#fff4e5", ground: "#a89a86", fill: 1.5, top: "#bcdcef", bottom: "#f4efe4", night: 0 };
const DAWN = { sun: "#ffb27a", power: 1.3, sky: "#ffdcc2", ground: "#a08e80", fill: 1.15, top: "#7f9fc7", bottom: "#f7c9a3", night: 0.5 };
const DUSK = { sun: "#ff8f59", power: 1.2, sky: "#ffc9a3", ground: "#8f7c74", fill: 1.05, top: "#5b6a9c", bottom: "#f2a679", night: 0.6 };
// Dark enough to be night, light enough to still see who is where in the house.
const NIGHT = { sun: "#8fa3dc", power: 0.45, sky: "#9fb2e0", ground: "#565a72", fill: 0.85, top: "#101a33", bottom: "#2a3553", night: 1 };

// The turning of the year here: 1 at midsummer, -1 at midwinter.
function summerness(date, south) {
  const t = Math.cos(((dayOfYear(date) - 172) / 365.25) * 2 * Math.PI);
  return south ? -t : t;
}

// ``arc``: how far across the sky the sun (by day) or the moon (by night) is, from 0 to pi; it runs back overnight,
// so the light never jumps.
export function lightAt(date, south = false) {
  const t = summerness(date, south);
  const rise = 6 - 1.2 * t, set = 18 + 1.5 * t;
  const hour = date.getHours() + date.getMinutes() / 60;
  const stops = [[rise - 1.2, NIGHT], [rise, DAWN], [rise + 1.5, DAY], [set - 1.5, DAY], [set, DUSK], [set + 1.2, NIGHT]];
  let look = NIGHT;
  for (let i = 0; i + 1 < stops.length; i++) {
    const [from, a] = stops[i], [to, b] = stops[i + 1];
    if (hour >= from && hour < to) look = between(a, b, (hour - from) / (to - from));
  }
  const up = hour >= rise && hour < set;
  const nightLong = 24 - (set - rise);
  const arc = up ? ((hour - rise) / (set - rise)) * Math.PI
    : (1 - (((hour - set + 24) % 24) / nightLong)) * Math.PI;
  return { ...look, arc, up };
}

// ---- the time of year ----

const WINTER = { leaves: ["#8a9a84", "#8a9a84", "#3f6b4c"], grass: "#e6ebe8", grassDark: "#cfd8d2", bare: 1, snow: 1 };
const THAW = { leaves: ["#9ab98a", "#b5c79a", "#4b7f55"], grass: "#b9c98f", grassDark: "#9fb37a", bare: 0.7, snow: 0 };
const SPRING = { leaves: ["#9ad17a", "#f2b6c6", "#6fb562"], grass: "#a8d884", grassDark: "#86bf6d", bare: 0, snow: 0 };
const SUMMER = { leaves: ["#4f9a4a", "#63a955", "#468a43"], grass: "#8fc46f", grassDark: "#6fa35c", bare: 0, snow: 0 };
const AUTUMN = { leaves: ["#d98a32", "#c9572c", "#4f7f4c"], grass: "#bcb96c", grassDark: "#a29a55", bare: 0, snow: 0 };
const LATE = { leaves: ["#b98a4c", "#a8703a", "#3f6b4c"], grass: "#a9a374", grassDark: "#8f8a60", bare: 0.9, snow: 0 };
// [day of the year in the north, what it looks like]; around the year.
const YEAR = [[10, WINTER], [50, WINTER], [80, THAW], [110, SPRING], [190, SUMMER], [240, SUMMER], [285, AUTUMN], [330, LATE], [355, WINTER], [375, WINTER]];

// What falls through the air, by the day of the year in the north.
function falling(day) {
  if (day >= 85 && day < 135) return "petal";
  if (day >= 265 && day < 335) return "leaf";
  if (day >= 345 || day < 70) return "snow";
  return null;
}

export function seasonAt(date, south = false) {
  let day = (dayOfYear(date) + (south ? 182 : 0)) % 365;
  const fall = falling(day);
  if (day < YEAR[0][0]) day += 365;
  for (let i = 0; i + 1 < YEAR.length; i++) {
    const [from, a] = YEAR[i], [to, b] = YEAR[i + 1];
    if (day >= from && day < to) return { ...between(a, b, (day - from) / (to - from)), fall };
  }
  return { ...WINTER, fall };
}
