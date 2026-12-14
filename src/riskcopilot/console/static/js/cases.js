/**
 * The case queue: the open cases by score, and one case with its alerts, history, notes and
 * the customer's contact tokens (which a person who is entitled can unmask for five minutes).
 *
 * ケースのキュー: 開いているケースをスコア順に。ケース1件には、アラート、履歴、調査メモ、顧客の連絡先のトークン
 * （権限のある人は、5 分だけマスクを解除できる）。
 */

import { get, post } from "./api.js";
import { busy, facts, fill, h, message, section, table } from "./dom.js";
import { money, score, when, words } from "./format.js";
import { tokenChip } from "./unmask.js";

/**
 * The list of open cases, with a switch for "only mine".
 *
 * 開いているケースの一覧。「自分の担当だけ」の切り替えつき。
 */
async function list(main, me, mine) {
  const cases = await get(`/api/cases?limit=100${mine ? "&mine=true" : ""}`);
  const toggle = h("input", { type: "checkbox", checked: mine, onchange: () => list(main, me, toggle.checked) });
  fill(
    main,
    h("div", { class: "row" }, h("h2", null, "Case queue"), h("label", { class: "check" }, toggle, "Only cases assigned to me")),
    table(
      [
        { title: "Case", cell: (row) => h("a", { href: `#cases/${row.case_id}` }, row.case_id) },
        { title: "Customer", cell: (row) => h("code", null, row.customer_ref) },
        { title: "Highest score", class: "number", cell: (row) => score(row.max_score) },
        { title: "Alerts", class: "number", cell: (row) => row.alerts },
        { title: "Ring", cell: (row) => (row.ring_id ? h("a", { href: `#rings/${row.ring_id}` }, row.ring_id) : "") },
        { title: "Assigned to", cell: (row) => row.assigned_to || "" },
        { title: "Last alert", cell: (row) => when(row.last_alert_at) },
      ],
      cases,
      mine ? "No open case is assigned to you." : "No open cases.",
    ),
  );
}

/**
 * The investigation notes of a case and, for those who may write, the form for a new one.
 * A note with a name, a card number or contact data is refused by the server; its sentence is shown.
 *
 * ケースの調査メモと、書いてよい人には、新しいメモのフォーム。
 * 氏名・カード番号・連絡先を含むメモは、サーバーが断る。その文を見せる。
 */
function notes(found, me, reload) {
  if (found.notes === null) {
    return section("Investigation notes", h("p", { class: "hint" }, "Your role does not include investigation notes."));
  }
  const items = found.notes.map((note) =>
    h("li", null, h("p", null, note.body), h("p", { class: "hint" }, `${note.author}, ${when(note.created_at)}`)),
  );
  let form = null;
  if (me.permissions.includes("write_case_notes")) {
    const body = h("textarea", { required: true, maxlength: 4000, rows: 3, placeholder: "Refer to people by token or customer ID, never by name." });
    const save = h("button", { type: "submit" }, "Add note");
    const status = h("div");
    form = h(
      "form",
      {
        onsubmit: async (event) => {
          event.preventDefault();
          const saved = await busy(save, status, () => post(`/api/cases/${found.case_id}/notes`, { body: body.value }));
          if (saved) reload("Note added.");
        },
      },
      h("label", null, "New note", body),
      h("div", { class: "row" }, save),
      status,
    );
  }
  return section(
    `Investigation notes (${items.length})`,
    items.length ? h("ul", { class: "notes" }, items) : h("p", { class: "hint" }, "No notes yet."),
    form,
  );
}

/**
 * One case. / ケース1件。
 */
async function detail(main, me, caseId, note = "") {
  const found = await get(`/api/cases/${encodeURIComponent(caseId)}`);

  /**
   * Draw the case again with a message on top. / メッセージを上に付けて、ケースを描き直す。
   */
  const reload = (text) => detail(main, me, caseId, text);
  const status = h("div");
  let take = null;
  if (me.permissions.includes("work_cases") && found.assigned_to !== me.user_id) {
    take = h(
      "button",
      {
        type: "button",
        onclick: async () => {
          const taken = await busy(take, status, () => post(`/api/cases/${found.case_id}/assign`));
          if (taken) reload("The case is assigned to you.");
        },
      },
      "Take this case",
    );
  }
  fill(
    main,
    h("p", null, h("a", { href: "#cases" }, "← Case queue")),
    note ? message("ok", note) : null,
    h(
      "div",
      { class: "row" },
      h("h2", null, `Case ${found.case_id}`),
      take,
      me.permissions.includes("use_copilot") ? h("a", { href: `#chat/case:${found.case_id}` }, "Ask the copilot about this case") : null,
    ),
    status,
    facts([
      ["Customer", h("code", null, found.customer_ref)],
      ["Status", words(found.status)],
      ["Highest score", score(found.max_score)],
      ["Alerts", found.alerts],
      ["Ring", found.ring_id ? h("a", { href: `#rings/${found.ring_id}` }, found.ring_id) : null],
      ["Assigned to", found.assigned_to || "nobody"],
      ["Opened", when(found.opened_at)],
      ["Last alert", when(found.last_alert_at)],
    ]),
    section(
      "Customer contact (masked)",
      h("p", { class: "hint" }, "A clear value is shown for five minutes, to those the policy allows, and every request is in the audit log."),
      h("ul", { class: "tokens" }, found.contact_tokens.map((token) => h("li", null, tokenChip(token, found.case_id)))),
    ),
    section(
      `Alerts (${found.alert_list.length} shown)`,
      table(
        [
          { title: "Transaction", cell: (row) => h("code", null, row.txn_id) },
          { title: "Score", class: "number", cell: (row) => score(row.score) },
          { title: "Band", cell: (row) => h("span", { class: `badge band-${row.band}` }, words(row.band)) },
          { title: "Amount", class: "number", cell: (row) => money(row.amount, row.currency) },
          { title: "Merchant", cell: (row) => h("code", null, row.merchant_id) },
          { title: "Method", cell: (row) => words(row.payment_method) },
          { title: "Reasons", cell: (row) => row.reason_codes.join(", ") },
          { title: "Raised", cell: (row) => when(row.raised_at) },
        ],
        found.alert_list,
        "No alerts.",
      ),
    ),
    notes(found, me, reload),
    section(
      "History of actions",
      found.events.length
        ? h("ul", null, found.events.map((event) =>
            h("li", null, `${when(event.created_at)} — ${event.summary} (${event.actor}) `,
              event.action_id ? h("a", { href: `#actions/${event.action_id}` }, "open") : null)))
        : h("p", { class: "hint" }, "No privileged action on this case."),
    ),
  );
}

/**
 * The cases screen. In: the element to draw into, the logged-in person, the rest of the address.
 *
 * ケースの画面。入力: 描く先の要素、ログインしている人、アドレスの残りの部分。
 */
export function render(main, me, [caseId] = []) {
  return caseId ? detail(main, me, caseId) : list(main, me, false);
}
