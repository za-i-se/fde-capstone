/**
 * The dispute workbench: the queue by deadline, and one dispute with its evidence, the drafted
 * representment with its sources, and the proposal to submit it.
 *
 * A merchant user gets the same screen with the disputes of their own merchant only, and
 * without the evidence pack: the server returns no more than that.
 *
 * 異議の作業台: 期限順のキュー。異議1件には、証拠、出典つきの反論の下書き、提出の提案。
 *
 * 加盟店ユーザーにも同じ画面を出すが、中身は自分の加盟店の異議だけで、証拠の一式はない:
 * サーバーが、それ以上を返さない。
 */

import { get, newKey, post } from "./api.js";
import { proposable, sendProposal } from "./actions.js";
import { busy, facts, fill, h, message, section, table } from "./dom.js";
import { hoursLeft, money, when, words } from "./format.js";

/**
 * The queue. Staff see urgency and missing evidence; a merchant user sees their own disputes.
 *
 * キュー。社員には、急ぎの度合いと足りない証拠を見せる。加盟店ユーザーには、自分の異議を見せる。
 */
async function list(main, me, atRisk) {
  const staff = me.permissions.includes("read_disputes");
  const disputes = await get(`/api/disputes?limit=200${atRisk ? "&at_risk=true" : ""}`);
  const toggle = h("input", { type: "checkbox", checked: atRisk, onchange: () => list(main, me, toggle.checked) });
  const columns = [
    { title: "Dispute", cell: (row) => h("a", { href: `#disputes/${row.dispute_id}` }, row.dispute_id) },
    { title: "Merchant", cell: (row) => h("code", null, row.merchant_id) },
    { title: "Reason", cell: (row) => `${row.reason_code} ${words(row.category || row.reason_text)}` },
    { title: "Amount", class: "number", cell: (row) => money(row.amount, row.currency) },
    { title: "Due", cell: (row) => when(row.due_at) },
  ];
  if (staff) {
    columns.push(
      { title: "Time left", cell: (row) => h("span", { class: `badge bucket-${row.bucket}` }, hoursLeft(row.hours_left)) },
      { title: "Missing evidence", cell: (row) => (row.evidence_complete ? "complete" : row.missing_evidence.map(words).join(", ")) },
    );
  } else {
    columns.push({ title: "Status", cell: (row) => words(row.status) });
  }
  fill(
    main,
    h(
      "div",
      { class: "row" },
      h("h2", null, "Dispute workbench"),
      staff ? h("label", { class: "check" }, toggle, "Only overdue or due within 48 hours") : null,
    ),
    h("p", { class: "hint" }, `${disputes.length} disputes shown, most urgent first.`),
    table(columns, disputes, "No open disputes."),
  );
}

/**
 * The evidence of a dispute: what the reason code requires, what is on file, and the documents.
 *
 * 異議の証拠: 理由コードが求めるもの、手元にあるもの、文書。
 */
function evidenceBlock(evidence) {
  const state = evidence.sufficient
    ? message("ok", "Every required kind of evidence is on file.")
    : message("error", `Missing: ${evidence.missing.map(words).join(", ")}.`);
  const transaction = evidence.transaction || {};
  const history = evidence.customer_history || {};
  return section(
    "Evidence",
    state,
    facts([
      ["Required", evidence.required.map(words).join(", ")],
      ["On file", evidence.on_file.map(words).join(", ")],
      ["Transaction", transaction.txn_id ? `${transaction.txn_id}, ${when(transaction.occurred_at)}, ${money(transaction.amount, transaction.currency)}` : null],
      ["Card", transaction.card_last4 ? `${transaction.card_bin}…${transaction.card_last4}` : null],
      ["Risk score", transaction.score === undefined ? null : `${transaction.score} (${transaction.band})`],
      ["Customer", transaction.customer_ref ? h("code", null, transaction.customer_ref) : null],
      ["Earlier purchases", history.earlier_purchases],
      ["Earlier purchases at this merchant", history.earlier_purchases_at_this_merchant],
      ["Earlier refunds", history.earlier_refunds],
      ["Case", evidence.case_id ? h("a", { href: `#cases/${evidence.case_id}` }, evidence.case_id) : null],
      ["Ring", evidence.ring_id ? h("a", { href: `#rings/${evidence.ring_id}` }, evidence.ring_id) : null],
      ["Complaints", (evidence.complaints || []).join(", ")],
    ]),
    evidence.documents.map((document) =>
      h(
        "details",
        null,
        h("summary", null, h("code", null, document.doc_id), ` ${words(document.declared_type)} (${document.format}, read by ${document.extraction})`),
        h("pre", null, document.body),
      ),
    ),
  );
}

/**
 * The latest draft: the letter, and each claim with the sources that were checked for it.
 * Claims that could not be confirmed are listed apart and are not part of the letter.
 *
 * 最新の下書き: 反論文と、主張ごとの、確かめた出典。
 * 確かめられなかった主張は、別に並べる。反論文には入っていない。
 */
function draftBlock(draft) {
  if (!draft) return section("Draft", h("p", { class: "hint" }, "No draft yet."));
  return section(
    `Draft ${draft.draft_id} (${words(draft.status)}, ${when(draft.created_at)}, ${draft.model || "no model"})`,
    draft.letter ? h("pre", { class: "letter" }, draft.letter) : h("p", { class: "hint" }, "No letter was written."),
    (draft.missing_evidence || []).length ? message("error", `Missing evidence: ${draft.missing_evidence.map(words).join(", ")}.`) : null,
    (draft.notes || []).map((note) => h("p", { class: "hint" }, note)),
    h("h5", null, `Claims with their sources (${draft.claims.length})`),
    h("ol", null, draft.claims.map((claim) => h("li", null, claim.text, " ", claim.sources.map((source) => h("code", { class: "source" }, source))))),
    (draft.dropped_claims || []).length
      ? h(
          "div",
          { class: "unconfirmed" },
          h("h5", null, `Left out: not confirmed by the sources (${draft.dropped_claims.length})`),
          h("ul", null, draft.dropped_claims.map((claim) => h("li", null, claim.text, claim.reason ? ` — ${claim.reason}` : ""))),
        )
      : null,
  );
}

/**
 * One dispute. / 異議1件。
 */
async function detail(main, me, disputeId, note = "") {
  const found = await get(`/api/disputes/${encodeURIComponent(disputeId)}`);
  const dispute = found.dispute;

  /**
   * Draw the dispute again with a message on top. / メッセージを上に付けて、異議を描き直す。
   */
  const reload = (text) => detail(main, me, disputeId, text);
  const status = h("div");
  const steps = [];
  if (me.permissions.includes("propose_representment") && found.evidence) {
    const write = h(
      "button",
      {
        type: "button",
        onclick: async () => {
          const result = await busy(write, status, () => post(`/api/disputes/${dispute.dispute_id}/draft`));
          if (result) reload(`Draft finished: ${words(result.status)}.`);
        },
      },
      found.draft ? "Draft again" : "Draft the representment",
    );
    steps.push(write);
  }
  let submit = null;
  if (found.representment) {
    submit = h("p", null, "Representment: ", h("a", { href: `#actions/${found.representment.action_id}` }, words(found.representment.status)));
  } else if (proposable(me).includes("representment") && found.draft) {
    const key = newKey();
    const reason = h("input", { type: "text", required: true, maxlength: 500, placeholder: "Why it is ready to submit" });
    const send = h("button", { type: "submit", class: "primary" }, "Propose to submit");
    submit = h(
      "form",
      {
        class: "row",
        onsubmit: async (event) => {
          event.preventDefault();
          const proposal = { action_type: "representment", target: dispute.dispute_id, reason: reason.value };
          const stored = await busy(send, status, () => sendProposal(proposal, key));
          if (stored) reload(`Proposed. Status: ${stored.status}.`);
        },
      },
      reason,
      send,
    );
  }
  fill(
    main,
    h("p", null, h("a", { href: "#disputes" }, "← Dispute workbench")),
    note ? message("ok", note) : null,
    h(
      "div",
      { class: "row" },
      h("h2", null, `Dispute ${dispute.dispute_id}`),
      me.permissions.includes("use_copilot") ? h("a", { href: `#chat/dispute:${dispute.dispute_id}` }, "Ask the copilot about this dispute") : null,
    ),
    facts([
      ["Merchant", `${dispute.merchant_id}${found.evidence ? ` (${found.evidence.merchant_name})` : ""}`],
      ["Network", dispute.network],
      ["Reason", `${dispute.reason_code} ${dispute.reason_text}`],
      ["Amount", money(dispute.amount, dispute.currency)],
      ["Transaction", h("code", null, dispute.txn_id)],
      ["Received", when(dispute.received_at)],
      ["Due", when(dispute.due_at)],
      ["Status", words(dispute.status)],
    ]),
    found.evidence ? evidenceBlock(found.evidence) : null,
    found.evidence ? draftBlock(found.draft) : null,
    steps.length || submit ? section("Next step", h("div", { class: "row" }, steps), submit, status) : null,
  );
}

/**
 * The disputes screen. In: the element to draw into, the logged-in person, the rest of the address.
 *
 * 異議の画面。入力: 描く先の要素、ログインしている人、アドレスの残りの部分。
 */
export function render(main, me, [disputeId] = []) {
  return disputeId ? detail(main, me, disputeId) : list(main, me, false);
}
