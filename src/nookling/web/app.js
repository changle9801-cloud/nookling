// The way in: the first-run wizard and signing in. Once in, home.js takes the page.

import { t } from "/static/i18n.js"; // the page's words, loaded in the owner's language (pages.md, 6)
import { api, field, form, h } from "/static/ui.js";
import { home } from "/static/home.js";

const app = document.getElementById("app");
// The owner's time zone: the home keeps their time of day, wherever the server runs.
const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || "";
const under = (words) => h("small", { class: "muted" }, words);

function show(...children) {
  document.body.classList.remove("house-page");
  app.className = "card";
  app.replaceChildren(h("div", { class: "mark", "aria-hidden": "true" }, "⌂"), ...children);
  app.querySelector("input")?.focus();
}

function enter() {
  home(app, signIn);
}

function setup(state) {
  const name = h("input", { autocomplete: "nickname", maxlength: 20, required: true });
  const pass = h("input", { type: "password", autocomplete: "new-password", minlength: 8, required: true });
  const again = h("input", { type: "password", autocomplete: "new-password", minlength: 8, required: true });
  const code = h("input", { inputmode: "numeric", autocomplete: "one-time-code", maxlength: 6, required: true });
  show(
    h("h1", {}, t("app.welcome_to_your_nook")),
    h("p", { class: "muted" }, t("app.first_tell_the_home")),
    form(t("app.that_s_it"), async () => {
      if (pass.value !== again.value) throw new Error(t("app.the_two_passwords_differ"));
      await api("POST", "/api/setup", { name: name.value, password: pass.value, code: code.value, timezone });
      enter();
    },
    field(t("app.what_should_we_call"), name, under(t("app.the_family_will_call"))),
    field(t("app.password"), pass, under(t("app.at_least_8_characters"))),
    field(t("app.again"), again),
    state.code_needed ? field(t("app.setup_code"), code, under(t("app.you_opened_this_from"))) : null),
  );
}

function signIn() {
  const pass = h("input", { type: "password", autocomplete: "current-password", required: true });
  show(
    h("h1", {}, t("app.home")),
    form(t("app.come_in"), async () => {
      await api("POST", "/api/login", { password: pass.value, timezone });
      enter();
    }, field(t("app.password"), pass, under(t("app.forgot_it_on_the")))),
  );
}

try {
  const state = await api("GET", "/api/session");
  if (!state.set_up) setup(state);
  else if (!state.signed_in) signIn();
  else enter();
} catch {
  show(h("h1", {}, "Nookling · 小窝"), h("p", { class: "error" }, t("app.can_t_reach_the")));
}
