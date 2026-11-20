// Hindsight's settings live on its plugin card. Saving or validating does not select it as the recall engine.

import { t } from "/static/i18n.js";
import { api, field, h } from "/static/ui.js";

export function hindsightSettings() {
  const box = h("div", { class: "vectors" });

  async function refresh(message = "") {
    let s;
    try {
      s = await api("GET", "/api/plugins/hindsight/settings");
    } catch (err) {
      box.replaceChildren(h("p", { class: "error", role: "alert" }, err.message),
        h("button", { type: "button", onclick: () => refresh() }, t("hindsight.retry")));
      return;
    }

    const said = h("p", { class: "small muted", role: "status", "aria-live": "polite" }, message);
    const url = h("input", { type: "url", required: true, value: s.base_url, placeholder: "http://127.0.0.1:8888" });
    const prefix = h("input", { required: true, value: s.bank_prefix, autocomplete: "off" });
    const key = h("input", { type: "password", autocomplete: "new-password",
      placeholder: s.key_hint ? t("hindsight.key_saved", { hint: s.key_hint }) : t("hindsight.key_optional") });
    const clearKey = h("input", { type: "checkbox", disabled: !s.key_hint });
    clearKey.addEventListener("change", () => {
      key.disabled = clearKey.checked;
      if (clearKey.checked) key.value = "";
    });
    const budget = h("select", {}, ...["low", "mid", "high"].map((value) =>
      h("option", { value, selected: value === s.budget }, t(`hindsight.budget.${value}`))));
    const maxTokens = h("input", { type: "number", required: true, min: 256, max: 8192, step: 1,
      value: s.max_tokens, style: "width: 8em" });
    const rerankUrl = h("input", { type: "url", pattern: "https?://.+", value: s.rerank_url || "",
      placeholder: "http://127.0.0.1:18889" });
    const evidenceUrl = h("input", { type: "url", pattern: "https?://.+", value: s.evidence_url || "",
      placeholder: "http://127.0.0.1:18890" });
    const controls = [];

    // 谁来处理 (hindsight/relay.py): a connection of the home does the service's model calls, in its ledger.
    const worker = h("select", {},
      h("option", { value: "", selected: !s.worker }, t("hindsight.worker_service")),
      ...(s.workers || []).map((w) => h("option", { value: w.id, disabled: Boolean(w.why_not), selected: w.id === s.worker },
        `${w.name}${w.model ? ` · ${w.model}` : ""}${w.used_by.length ? `（${t("hindsight.worker_used_by", { names: w.used_by.join(t("list.sep")) })}）` : ""}${w.why_not ? ` — ${w.why_not}` : ""}`)));
    const relayBase = `http://host.docker.internal:${location.port || (location.protocol === "https:" ? 443 : 80)}/api/hindsight/llm/v1`;
    const envLines = [
      "HINDSIGHT_LLM_PROVIDER=openai",
      `HINDSIGHT_LLM_BASE_URL=${relayBase}`,
      `HINDSIGHT_LLM_MODEL=${s.relay_model}`,
      `HINDSIGHT_LLM_API_KEY=${s.relay_token}`,
    ].join("\n");
    const relayHow = h("details", { class: "shelf" }, h("summary", { class: "small" }, t("hindsight.relay_how")),
      h("p", { class: "small muted" }, t("hindsight.relay_hint")),
      h("pre", { class: "small mono relay-env" }, envLines),
      h("div", { class: "row-buttons" },
        h("button", { type: "button", onclick: async () => {
          try { await navigator.clipboard.writeText(envLines); said.textContent = t("hindsight.relay_copied"); }
          catch { said.textContent = t("hindsight.relay_copy_failed"); }
        } }, t("hindsight.relay_copy")),
        h("button", { type: "button", onclick: async () => {
          if (!confirm(t("hindsight.relay_new_ask"))) return;
          try { await api("PUT", "/api/plugins/hindsight/settings", { new_relay_token: true }); await refresh(t("hindsight.relay_new_done")); }
          catch (err) { said.textContent = err.message; }
        } }, t("hindsight.relay_new"))));

    async function saveSettings() {
      if (![url, prefix, maxTokens, rerankUrl, evidenceUrl].every((input) => input.reportValidity())) return false;
      await api("PUT", "/api/plugins/hindsight/settings", {
        base_url: url.value.trim(), bank_prefix: prefix.value.trim(), api_key: key.value,
        clear_key: clearKey.checked, budget: budget.value, max_tokens: Number(maxTokens.value),
        rerank_url: rerankUrl.value.trim(), evidence_url: evidenceUrl.value.trim(),
        worker: worker.value ? Number(worker.value) : null,
      });
      return true;
    }

    async function act(validate) {
      controls.forEach((button) => { button.disabled = true; });
      said.textContent = validate ? t("hindsight.testing") : t("hindsight.saving");
      try {
        if (!await saveSettings()) { said.textContent = ""; return; }
        let result = t("hindsight.saved");
        if (validate) {
          const checked = await api("POST", "/api/plugins/hindsight/try");
          if (!checked.ok || !checked.cleanup) throw new Error(t("hindsight.incomplete"));
          result = t("hindsight.test_passed", { retained: checked.retained, recalled: checked.recalled });
        }
        await refresh(result);
      } catch (err) {
        said.textContent = err.message;
      } finally {
        controls.forEach((button) => { button.disabled = false; });
      }
    }

    const save = h("button", { type: "button", class: "primary", onclick: () => act(false) }, t("hindsight.save"));
    const test = h("button", { type: "button", onclick: () => act(true) }, t("hindsight.test"));
    controls.push(save, test);
    const status = s.status || {};
    const state = status.documents > 0
      ? t("hindsight.synced", { members: status.members, documents: status.documents })
      : t("hindsight.not_synced");
    const last = status.last_sync ? new Date(status.last_sync * 1000).toLocaleString() : "";

    box.replaceChildren(...[
      h("p", { class: "small" }, t("hindsight.destination"), h("span", { class: "tag" }, s.where || s.base_url)),
      h("p", { class: "small muted" }, t("hindsight.select_hint")),
      field(t("hindsight.worker"), worker, t("hindsight.worker_hint")),
      relayHow,
      field(t("hindsight.address"), url, t("hindsight.address_hint")),
      field(t("hindsight.key"), key),
      h("label", { class: "check small" }, clearKey, ` ${t("hindsight.clear_key")}`),
      field(t("hindsight.prefix"), prefix, t("hindsight.prefix_hint")),
      field(t("hindsight.depth"), budget, t("hindsight.depth_hint")),
      field(t("hindsight.max_tokens"), maxTokens, t("hindsight.max_tokens_hint")),
      field(t("hindsight.rerank_url"), rerankUrl, t("hindsight.rerank_url_hint")),
      field(t("hindsight.evidence_url"), evidenceUrl, t("hindsight.evidence_url_hint")),
      h("p", { class: "small muted" }, state, last ? ` ${t("hindsight.last_sync", { when: last })}` : ""),
      status.pending > 0 ? h("p", { class: "small muted" }, t("hindsight.pending", { count: status.pending })) : null,
      status.last_error ? h("p", { class: "small bad" }, t("hindsight.last_error", { error: status.last_error })) : null,
      h("p", { class: "small muted" }, t("hindsight.test_hint")),
      h("div", { class: "row-buttons" }, save, test), said,
    ].filter((part) => part != null));
  }

  return { box, refresh };
}
