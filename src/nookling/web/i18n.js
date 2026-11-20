// The page's words in the owner's language (pages.md, 6): t("key", { name }) instead of the words themselves.
// The words are in i18n/<language>.json. The language follows the browser until the owner picks one in 设置,
// which is kept in this browser. A key a language lacks falls back to Chinese, then to the key itself.

export const LANGUAGES = { zh: "中文", en: "English" };
const KEY = "nookling.lang";
const FALLBACK = "zh";

let lang = FALLBACK;
let words = {};
let fallback = {};

function stored() {
  try {
    return localStorage.getItem(KEY);
  } catch {
    return null; // a private window: the browser's language
  }
}

// The owner's pick, else the first of the browser's languages there are words for, else English.
function pick() {
  const own = stored();
  if (own && own in LANGUAGES) return own;
  for (const l of navigator.languages || [navigator.language || ""]) {
    const base = l.toLowerCase().split("-")[0];
    if (base in LANGUAGES) return base;
  }
  return "en";
}

async function get(l) {
  const res = await fetch(`/static/i18n/${l}.json`, { cache: "no-store" });
  return res.ok ? res.json() : {};
}

// Once, before anything is shown.
export async function load() {
  lang = pick();
  fallback = await get(FALLBACK).catch(() => ({}));
  words = lang === FALLBACK ? fallback : await get(lang).catch(() => ({}));
  document.documentElement.lang = lang === "zh" ? "zh-CN" : lang;
}

export function language() {
  return lang;
}

export function has(key) {
  return key in words || key in fallback;
}

// "{name}" in the words is filled from vars.
export function t(key, vars = {}) {
  const said = words[key] ?? fallback[key] ?? key;
  return said.replace(/\{(\w+)\}/g, (all, name) => (name in vars ? String(vars[name]) : all));
}

// The owner picked a language: kept in this browser, and the page is shown again in it.
export function setLanguage(l) {
  try {
    localStorage.setItem(KEY, l);
  } catch {
    /* a private window: only until the page is closed */
  }
  location.reload();
}

// Loaded before any page module that imports t() runs, so words in their top-level constants are right too.
await load();

// The built-in furniture's names and shelf tags in the owner's language (they come from the catalog, in
// Chinese). ``kinds``: a list of kinds with ids, or {id: kind}. The owner's own furniture keeps its name.
export function furnitureWords(kinds) {
  const list = Array.isArray(kinds) ? kinds.map((k) => [k.id, k]) : Object.entries(kinds || {});
  for (const [id, k] of list) {
    if (has(`kind.${id}`)) k.name = t(`kind.${id}`);
    if (k.tags) k.tags = k.tags.map((tag) => (has(`tag.${tag}`) ? t(`tag.${tag}`) : tag));
  }
  return kinds;
}
