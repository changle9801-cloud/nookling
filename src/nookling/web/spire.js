// 杀戮尖塔's own page (n4g-spire.md, 3): who may play and for how long, whether by themselves while nobody is
// at the computer, starting a session for someone, saving and pausing, and how the last sessions went.

import { t } from "/static/i18n.js";
import { api, field, h } from "/static/ui.js";

export function spireSettings() {
  const box = h("div", { class: "spire" });
  let timer = null;

  async function refresh() {
    const [s, g, fam] = await Promise.all([
      api("GET", "/api/plugins/spire/settings"), api("GET", "/api/games/spire"), api("GET", "/api/members"),
    ]);
    const said = h("p", { class: "small muted" });
    const who = fam.members.map((m) => h("label", { class: "check small" },
      h("input", { type: "checkbox", value: m.id, checked: s.members.includes(m.id) }), ` ${m.name}`));
    const install = h("input", { value: s.install_dir, placeholder: t("spire.install_example") });
    const num = (key, v) => h("input", { type: "number", min: 1, value: v, "data-key": key, style: "width: 6em" });
    const minutes = num("minutes", s.minutes), decisions = num("decisions", s.decisions), idle = num("idle_minutes", s.idle_minutes);
    const autoplay = h("input", { type: "checkbox", checked: s.autoplay });
    const companions = h("input", { type: "checkbox", checked: s.companions });
    const share = h("input", { type: "checkbox", checked: s.share });
    const save = h("button", { type: "button", class: "primary", onclick: async () => {
      try {
        await api("PUT", "/api/plugins/spire/settings", {
          members: who.map((l) => l.querySelector("input")).filter((i) => i.checked).map((i) => i.value),
          install_dir: install.value, minutes: minutes.value, decisions: decisions.value,
          idle_minutes: idle.value, autoplay: autoplay.checked, companions: companions.checked, share: share.checked,
        });
        said.textContent = t("spire.saved");
        await refresh();
      } catch (err) { said.textContent = err.message; }
    } }, t("spire.save"));

    // Now: who is playing, or start someone.
    const allowed = fam.members.filter((m) => s.members.includes(m.id));
    const pick = h("select", {}, ...allowed.map((m) => h("option", { value: m.id }, m.name)));
    const now = g.running
      ? h("div", { class: "row-buttons" },
        h("span", { class: "small" }, t("spire.a_is_playing_floor", { a: g.running_name, b: g.latest.floor ?? "?", c: g.latest.actions ?? 0 })),
        h("button", { type: "button", onclick: async () => { await api("POST", "/api/games/spire/stop"); await refresh(); } }, t("spire.save_and_pause")))
      : allowed.length && s.installed
        ? h("div", { class: "row-buttons" }, h("span", { class: "small" }, t("spire.now_let")), pick,
          h("button", { type: "button", onclick: async () => {
            try { await api("POST", "/api/games/spire/start", { member: pick.value }); await refresh(); } catch (err) { alert(err.message); }
          } }, t("spire.start")), h("span", { class: "muted small" }, t("spire.the_game_window_opens")))
        : h("p", { class: "muted small" }, s.installed ? t("spire.pick_who_may_play") : t("spire.fill_in_where_the"));

    const recent = g.receipts.map((r) => h("li", { class: "small" },
      h("strong", {}, r.name), ` ${new Date(r.started_at * 1000).toLocaleString()} · ${r.summary}`,
      r.status === "error" ? h("span", { class: "bad" }, t("spire.failed_a", { a: r.stopped_because })) : null));

    box.replaceChildren(...[
      h("div", { class: "row-buttons" }, h("span", { class: "small" }, t("spire.who_may_play")), ...who),
      field(t("spire.where_the_game_is"), install, s.installed ? t("spire.found_the_game_and") : t("spire.the_folder_with_desktop")),
      h("div", { class: "row-buttons" }, field(t("spire.longest_run_minutes"), minutes), field(t("spire.longest_run_moves"), decisions), field(t("spire.computer_idle_for_minutes"), idle)),
      h("label", { class: "check small" }, autoplay, t("spire.while_you_re_away")),
      h("label", { class: "check small" }, companions, t("spire.a_member_may_call")),
      h("label", { class: "check small" }, share, t("spire.they_may_post_a")),
      h("div", { class: "row-buttons" }, save), said,
      h("h4", {}, t("spire.now")), now,
      recent.length ? h("h4", {}, t("spire.recent_games")) : null, recent.length ? h("ul", { class: "spire-recent" }, ...recent) : null,
    ].filter(Boolean));
    clearTimeout(timer);
    if (g.running && box.isConnected) timer = setTimeout(refresh, 4000); // while someone plays, keep up
  }

  return { box, refresh };
}
