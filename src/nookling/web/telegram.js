// 设置 → 插件 → Telegram 桥: the bots' tokens (only their last few characters are ever shown), whose Telegram
// accounts are the owner's, the group, who looks at pictures, and how the bridge is doing.

import { t } from "/static/i18n.js";
import { api, field, form, h } from "/static/ui.js";

export function telegramSettings() {
  const box = h("div", { class: "plugin-settings" });

  async function refresh() {
    show(await api("GET", "/api/plugins/telegram/settings"));
  }

  function show(s) {
    const token = (hint) => h("input", { type: "password", autocomplete: "off",
      placeholder: hint ? t("telegram.saved_a_leave_empty", { a: hint }) : t("telegram.the_token_from_botfather") });
    const controller = token(s.controller);
    const bots = s.bots.map((b) => ({ ...b, input: token(b.token) }));
    const owners = h("input", { value: s.owners.join(", "), placeholder: t("telegram.like_123456789_the_controller") });
    const chat = h("input", { value: s.chat ?? "", placeholder: t("telegram.empty_the_first_group") });
    const look = h("select", {}, h("option", { value: "" }, t("telegram.automatic_the_first_member")),
      ...s.bots.map((b) => h("option", { value: b.id }, b.name)), h("option", { value: "off" }, t("telegram.don_t_look_at")));
    look.value = s.look;
    const st = s.status || {};
    box.replaceChildren(
      h("p", { class: "small" }, t("telegram.state_a", { a: st.state || "—" }), st.controller ? t("telegram.controller_a", { a: st.controller }) : ""),
      ...(st.warnings || []).map((w) => h("p", { class: "small warn" }, w)),
      h("details", {}, h("summary", { class: "small" }, t("telegram.how_to_connect")),
        h("ol", { class: "small muted" },
          h("li", {}, t("telegram.in_telegram_find_botfather")),
          h("li", {}, t("telegram.controller_bot_in_botfather")),
          h("li", {}, t("telegram.add_all_the_bots")),
          h("li", {}, t("telegram.fill_in_the_tokens")),
          h("li", {}, t("telegram.after_saving_say_something")))),
      form(t("telegram.save"), async () => {
        const body = { owners: owners.value, chat: chat.value, look: look.value, bots: {} };
        if (controller.value) body.controller = controller.value;
        for (const b of bots) if (b.input.value) body.bots[b.id] = b.input.value;
        show(await api("PUT", "/api/plugins/telegram/settings", body));
      },
      field(t("telegram.controller_bot_s_token"), controller, t("telegram.it_listens_to_you")),
      h("div", { class: "bot-rows" }, ...bots.map((b) => field(t("telegram.a_s_bot", { a: b.name }), b.input))),
      field(t("telegram.your_telegram_user_id"), owners, t("telegram.only_these_accounts_count")),
      field(t("telegram.group_id"), chat),
      field(t("telegram.who_looks_at_your"), look, t("telegram.she_looks_with_her"))));
  }

  return { box, refresh };
}
