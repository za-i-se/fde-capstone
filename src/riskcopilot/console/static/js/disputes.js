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
import * as chat from "./chat.js";
import { busy, chips, facts, fill, h, lead, message, moment, pager, section, sortTitle, table, tiles } from "./dom.js";
import { count, describeReference, hoursLeft, money, shortWhen, when, words } from "./format.js";
import { PAGE_SIZE, address, apiQuery, pageOf, rangeText, sortChange } from "./listing.js";

const BUCKETS = { overdue: "Overdue", due_soon: "Due in 48 hours", later: "Later" };

/**
 * The short view of one dispute next to the list. / 一覧の横に出す、異議1件の要点。
 */
function summary(found) {
  const steps = [h("a", { class: "button primary", href: `#disputes/${found.dispute_id}` }, "Open dispute")];
  if (chat.available()) {
    steps.push(h("button", { type: "button", onclick: () => chat.open(`dispute:${found.dispute_id}`) }, "Ask copilot"));
  }
  return h(
    "aside",
    { class: "panel", "aria-label": `Dispute ${found.dispute_id}` },
    h("h3", null, `Dispute ${found.dispute_id}`),
    h("p", null, h("span", { class: `badge bucket-${found.bucket}` }, hoursLeft(found.hours_left))),
    facts([
      ["Merchant", h("code", null, found.merchant_id)],
      ["Reason", `${found.reason_code} ${words(found.category)}`],
      ["Amount", money(found.amount, found.currency)],
      ["Due", when(found.due_at)],
      ["Transaction", h("code", null, found.txn_id)],
      ["Evidence needed", found.required_evidence.map(words).join(", ")],
      ["Still missing", found.evidence_complete ? "nothing" : found.missing_evidence.map(words).join(", ")],
    ]),
    h("div", { class: "row" }, steps),
  );
}

/**
 * The disputes of a merchant user: their own merchant's, as the server returns them.
 *
 * 加盟店ユーザーの異議: 自分の加盟店のもの。サーバーが返したとおりに出す。
 */
async function ownList(main) {
  const disputes = await get("/api/disputes?limit=200");
  fill(
    main,
    h("h2", null, "Disputes"),
    h("p", { class: "hint" }, `${disputes.length} disputes of your merchant, nearest deadline first.`),
    table(
      [
        { title: "Dispute", cell: (row) => h("a", { href: `#disputes/${row.dispute_id}` }, row.dispute_id) },
        { title: "Reason", cell: (row) => `${row.reason_code} ${row.reason_text}` },
        { title: "Amount", class: "number", cell: (row) => money(row.amount, row.currency) },
        { title: "Due", cell: (row) => when(row.due_at) },
        { title: "Status", cell: (row) => words(row.status) },
      ],
      disputes,
      "No disputes.",
    ),
  );
}

/**
 * The work list of open disputes. Sorting, filters and the page come from the address.
 *
 * 開いている異議の作業の一覧。並べ方、絞り込み、ページは、アドレスから決まる。
 */
async function list(main, me, params) {
  if (!me.permissions.includes("read_disputes")) return ownList(main);
  const [disputes, numbers] = await Promise.all([
    get(`/api/disputes?${apiQuery(params, ["bucket", "incomplete", "sort", "order"])}`),
    get(`/api/disputes/summary?${apiQuery(params, ["bucket", "incomplete"], 0)}`),
  ]);
  const current = { sort: params.get("sort") || "urgency", order: params.get("order") || "asc" };
  const page = pageOf(params);
  const bucket = params.get("bucket");

  /**
   * The title of a column that can be sorted by. / 並べ替えのできる列の見出し。
   */
  const sortable = (title, column, usual) =>
    sortTitle(title, address("disputes", params, sortChange(current, column, usual)), current.sort === column ? current.order : null);
  const panel = h("div", { class: "split-side" });
  let rows = [];

  /**
   * Show one dispute in the panel next to the list and mark its row. / 異議1件を横の欄に出し、その行に印を付ける。
   */
  function select(found) {
    fill(panel, summary(found));
    for (const row of rows) row.classList.toggle("selected", row.getAttribute("data-id") === found.dispute_id);
  }

  const listing = table(
    [
      { title: "Dispute", cell: (row) => lead(h("a", { href: `#disputes/${row.dispute_id}` }, row.dispute_id), `${row.reason_code} · ${words(row.category)}`) },
      { title: sortable("Time left", "urgency", "asc"), cell: (row) => h("span", { class: `badge bucket-${row.bucket}` }, hoursLeft(row.hours_left)) },
      { title: sortable("Due", "due", "asc"), cell: (row) => moment(shortWhen(row.due_at), when(row.due_at)) },
      { title: sortable("Amount", "amount", "desc"), class: "number strong", cell: (row) => money(row.amount) },
      { title: sortable("Merchant", "merchant", "asc"), cell: (row) => h("code", null, row.merchant_id) },
      { title: "Evidence", cell: (row) => (row.evidence_complete ? h("span", { class: "badge ok" }, "Complete") : h("span", { class: "badge warn" }, `${row.missing_evidence.length} missing`)) },
    ],
    disputes,
    "No open dispute matches these filters.",
    (row) => ({
      "data-id": row.dispute_id,
      tabindex: 0,
      onclick: () => select(row),
      onkeydown: (event) => {
        if (event.key === "Enter" && event.target === event.currentTarget) select(row);
      },
    }),
  );
  rows = [...listing.querySelectorAll("tbody tr")];
  const all = !bucket && !params.get("incomplete");
  fill(
    main,
    h("h2", null, "Disputes"),
    tiles([
      { label: "Open", value: count(numbers.open), href: "#disputes", on: all },
      { label: "Overdue", value: count(numbers.overdue), tone: "bad", href: address("disputes", params, { bucket: "overdue" }), on: bucket === "overdue" },
      { label: "Due in 48 hours", value: count(numbers.due_soon), tone: "warn", href: address("disputes", params, { bucket: "due_soon" }), on: bucket === "due_soon" },
      { label: "Later", value: count(numbers.later), href: address("disputes", params, { bucket: "later" }), on: bucket === "later" },
      { label: "Evidence missing", value: count(numbers.incomplete), href: address("disputes", params, { incomplete: 1 }), on: Boolean(params.get("incomplete")) },
    ]),
    h(
      "div",
      { class: "toolbar" },
      chips([
        { label: "All", href: "#disputes", on: all },
        ...Object.entries(BUCKETS).map(([name, label]) => ({ label, href: address("disputes", params, { bucket: bucket === name ? null : name }), on: bucket === name })),
        { label: "Evidence missing", href: address("disputes", params, { incomplete: params.get("incomplete") ? null : 1 }), on: Boolean(params.get("incomplete")) },
      ]),
      h("span", { class: "hint" }, `${count(numbers.matching)} disputes match. Select a column title to sort.`),
    ),
    h("div", { class: "split" }, h("div", { class: "split-main" }, listing), panel),
    pager(
      rangeText(page, PAGE_SIZE, numbers.matching),
      page > 1 ? address("disputes", params, { page: page - 1 }) : null,
      page * PAGE_SIZE < numbers.matching ? address("disputes", params, { page: page + 1 }) : null,
    ),
  );
  if (disputes.length) select(disputes[0]);
  return undefined;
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
    h("ol", null, draft.claims.map((claim) => h("li", null, claim.text, " ", claim.sources.map((source) => h("span", { class: "source" }, describeReference(source).text))))),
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
    h("p", { class: "crumb" }, h("a", { href: "#disputes" }, "← Disputes")),
    note ? message("ok", note) : null,
    h(
      "div",
      { class: "title-row" },
      h("h2", null, `Dispute ${dispute.dispute_id}`),
      h("span", { class: "badge" }, words(dispute.status)),
      chat.available() ? h("button", { type: "button", onclick: () => chat.open(`dispute:${dispute.dispute_id}`) }, "Ask copilot about this dispute") : null,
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
 * The disputes screen. In: the element to draw into, the logged-in person, the rest of the
 * address, and the list state from the address.
 *
 * 異議の画面。入力: 描く先の要素、ログインしている人、アドレスの残りの部分、アドレスの中の一覧の状態。
 */
export function render(main, me, [disputeId] = [], params = new URLSearchParams()) {
  return disputeId ? detail(main, me, disputeId) : list(main, me, params);
}
