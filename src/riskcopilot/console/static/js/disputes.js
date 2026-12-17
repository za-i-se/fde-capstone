/**
 * The dispute workbench: the queue by deadline, and one dispute with its evidence, the drafted
 * representment with its sources, and the proposal to submit it.
 *
 * A merchant user gets the same screen with the disputes of their own merchant only, and
 * without the evidence pack: the server returns no more than that. What a merchant user can do
 * here is submit evidence: choose what a file is, pick the file, and watch what becomes of it.
 *
 * 異議の作業台: 期限順のキュー。異議1件には、証拠、出典つきの反論の下書き、提出の提案。
 *
 * 加盟店ユーザーにも同じ画面を出すが、中身は自分の加盟店の異議だけで、証拠の一式はない:
 * サーバーが、それ以上を返さない。加盟店ユーザーがここでできるのは、証拠を出すこと:
 * ファイルが何であるかを選び、ファイルを選び、その結果を見る。
 */

import { get, newKey, post, sendFile } from "./api.js";
import { proposable, sendProposal } from "./actions.js";
import * as chat from "./chat.js";
import { busy, chips, facts, fill, h, lead, message, moment, pager, raw, section, sortTitle, table, tiles } from "./dom.js";
import { card, count, describeReference, hoursLeft, money, shortWhen, when, words } from "./format.js";
import { PAGE_SIZE, address, apiQuery, pageOf, rangeText, sortChange } from "./listing.js";

const BUCKETS = { overdue: "Overdue", due_soon: "Due in 48 hours", later: "Later" };
// What a submitted file can be, the largest file the server takes, and how long to wait before
// looking again while a file is still being read.
// 出すファイルの種類、サーバーが受け取る最大の大きさ、ファイルを読んでいるあいだに見直すまでの時間。
const EVIDENCE_KINDS = ["order_confirmation", "delivery_proof", "customer_history", "merchant_notes"];
const MAX_FILE_BYTES = 5 * 1024 * 1024;
const LOOK_AGAIN_MS = 3000;
// Why a deadline was missed: the codes the server stores, in the order they are offered.
// 期限を過ぎた理由: サーバーが保存するコード。選択肢に出す順。
const OVERDUE_REASONS = ["evidence_missing", "merchant_did_not_answer", "missed_by_us", "not_worth_contesting", "other"];
const UPLOAD_STATUS = {
  received: ["badge", "Received, being read"],
  added: ["badge ok", "Added to the dispute"],
  rejected: ["badge warn", "Not accepted"],
};

/**
 * What was done about a dispute, as marks for its row: the merchant was asked, the team lead
 * decided, a missed deadline was recorded. Example: {decision: "accept"} -> "Accepted".
 *
 * dispute について行われたことを、行に付ける印にする: 加盟店に依頼した、チームリーダーが決めた、
 * 過ぎた期限を記録した。
 */
export function followUpMarks(row) {
  const marks = [];
  if (row.overdue_recorded) marks.push(["badge", "Loss recorded"]);
  if (row.decision === "accept") marks.push(["badge warn", "Accepted"]);
  if (row.decision === "contest") marks.push(["badge ok", "Contest"]);
  if (row.asked_at) marks.push(["badge", "Merchant asked"]);
  return marks;
}

/**
 * The marks of `followUpMarks` as elements, or a dash. / `followUpMarks` の印を要素にする。なければ「—」。
 */
function followUp(row) {
  const marks = followUpMarks(row);
  return marks.length ? h("span", null, marks.map(([look, text]) => h("span", { class: look }, text))) : "—";
}

/**
 * How each finding of the customer's fraud case looks in the list (ADR 0045): fraud is red, a
 * false alarm is plain, an open case is quiet text. The mark stands beside the dispute's ID and
 * names the case, so that it is not read as the reason of the dispute on the line below.
 *
 * 顧客の fraud case の判定ごとの、一覧での見た目（ADR 0045）: fraud は赤、誤検知は地味な色、
 * 開いている case は、静かな文字。印は dispute の ID の横に置き、「Case」と書く。下の行にある
 * dispute の理由と、読み違えないようにするため。
 */
const CASE_LOOK = {
  fraud: ["badge bad", "Case: fraud"],
  false_alarm: ["badge", "Case: false alarm"],
  open: ["quiet", "Case: open"],
};

/**
 * What the customer's fraud case found, as one sentence: which case, how and by whom it was
 * closed (or that it is open), and whether the disputed payment was one of its alerts. The
 * finding belongs to the customer's case, not to the payment alone, and the sentence says so.
 * Example: {verdict: "fraud", case_id: 812, closed_by: "u-analyst-1", closed_at: …, payment_alerted: false}
 * -> "Case 812 of this customer was closed as fraud (u-analyst-1, 2026-12-01 09:00 UTC). This
 * payment is not one of the alerts of that case."
 *
 * 顧客の fraud case が確かめたことを、1 文にする: どの case か、どう閉じたか・誰が閉じたか（または、
 * 開いていること）、異議のある支払いがそのアラートの 1 つだったか。判定は顧客の case のもので、
 * 支払い 1 件だけのものではない。文が、それを伝える。
 */
export function customerCaseText(found) {
  if (!found) return "This customer has no fraud case.";
  const payment = found.payment_alerted ? "This payment is one of the alerts of that case." : "This payment is not one of the alerts of that case.";
  if (found.verdict === "open") return `Case ${found.case_id} of this customer is open: the investigation is not finished. ${payment}`;
  const what = found.verdict === "fraud" ? "fraud" : "a false alarm";
  return `Case ${found.case_id} of this customer was closed as ${what} (${found.closed_by}, ${when(found.closed_at)}). ${payment}`;
}

/**
 * The mark of a list row for what the customer's fraud case found: [look, word, the sentence of
 * `customerCaseText`], or null when the customer has no case.
 * Example: {customer_case: {verdict: "fraud", …}} -> ["badge bad", "Case: fraud", "Case 812 of this customer …"].
 *
 * 一覧の行に付ける、顧客の fraud case の判定の印: [見た目, 言葉, `customerCaseText` の文]。
 * 顧客に case がなければ null。
 */
export function customerCaseMark(row) {
  const look = row.customer_case && CASE_LOOK[row.customer_case.verdict];
  return look ? [...look, customerCaseText(row.customer_case)] : null;
}

/**
 * One recorded step as a sentence. Example: an accepted dispute ->
 * "The team lead decided to accept the chargeback (u-approver1-1, 2026-12-01 09:00 UTC)".
 *
 * 記録されたステップ1つを、文にする。
 */
export function stepText(step) {
  const who = `(${step.by}, ${when(step.at)})`;
  const detail = step.detail || {};
  if (step.kind === "evidence_requested") return `Asked the merchant for: ${(detail.kinds || []).map(words).join(", ")} ${who}`;
  if (step.kind === "decided") {
    return detail.decision === "accept" ? `The team lead decided to accept the chargeback ${who}` : `The team lead decided to contest ${who}`;
  }
  if (step.kind === "overdue_recorded") return `Missed deadline recorded: ${words(detail.reason)}. Loss: ${money(detail.loss, detail.currency)} ${who}`;
  return `${words(step.kind)} ${who}`;
}

/**
 * What people did about missing evidence and the deadline (ADR 0044), oldest first. A note is
 * shown as it was written.
 *
 * 足りない証拠と期限について、人がしたこと（ADR 0044）。古い順。メモは、書かれたまま出す。
 */
function stepsBlock(steps) {
  if (!steps || !steps.length) return null;
  return section(
    "Follow-up",
    h("ul", null, steps.map((step) => h("li", null, stepText(step), step.note ? h("p", { class: "hint" }, raw(step.note)) : null))),
    h("p", { class: "hint" }, "Recorded steps. The dispute's status follows the network's file and is not changed by them."),
  );
}

/**
 * A small form that posts to one of the follow-up routes and draws the dispute again.
 * In: the fields, the button's text, a function that gives [path, body], what to say afterwards.
 *
 * フォローアップの経路の1つに送り、dispute を描き直す、小さなフォーム。
 */
function stepForm(fields, button, request, done, status, reload) {
  const send = h("button", { type: "submit" }, button);
  return h(
    "form",
    {
      class: "row",
      onsubmit: async (event) => {
        event.preventDefault();
        const [path, body] = request();
        const stored = await busy(send, status, () => post(path, body));
        if (stored) reload(done);
      },
    },
    fields,
    send,
  );
}

/**
 * The follow-up steps this person may take on this dispute now. The server says where the
 * deadline stands (`found.deadline`); the page reads no clock of its own.
 *
 *   an analyst, evidence missing, deadline not passed   -> ask the merchant
 *   the team lead (an approver), 48 hours or less left  -> accept or contest, with a reason
 *   the team lead, deadline passed, nothing recorded    -> record the reason; the loss is the amount
 *
 * この人が、いま、この dispute でできるフォローアップ。期限がどこにあるかは、サーバーが伝える
 * （`found.deadline`）。ページは、自分の時計を読まない。
 */
function followUpForms(me, found, status, reload) {
  const dispute = found.dispute;
  const base = `/api/disputes/${encodeURIComponent(dispute.dispute_id)}`;
  const recorded = (found.steps || []).some((step) => step.kind === "overdue_recorded");
  const forms = [];
  if (dispute.status !== "open" || found.representment) return forms;
  if (me.permissions.includes("request_evidence") && found.evidence && found.evidence.missing.length && found.deadline !== "overdue") {
    const note = h("input", { type: "text", maxlength: 300, placeholder: "A short note for the merchant (optional)", "aria-label": "Note for the merchant" });
    forms.push(
      stepForm([note], "Ask the merchant for the missing evidence", () => [`${base}/evidence-request`, { note: note.value }], "The merchant was asked. They see the request on their own screen.", status, reload),
    );
  }
  if (me.permissions.includes("decide_disputes") && found.deadline === "due_soon") {
    const decision = h("select", { required: true, "aria-label": "Decision" }, h("option", { value: "accept" }, "Accept the chargeback"), h("option", { value: "contest" }, "Contest"));
    const reason = h("input", { type: "text", required: true, maxlength: 300, placeholder: "Why", "aria-label": "Reason" });
    forms.push(stepForm([decision, reason], "Record the decision", () => [`${base}/decision`, { decision: decision.value, reason: reason.value }], "The decision was recorded.", status, reload));
  }
  if (me.permissions.includes("decide_disputes") && found.deadline === "overdue" && !recorded) {
    const reason = h("select", { required: true, "aria-label": "Why the deadline was missed" }, OVERDUE_REASONS.map((name) => h("option", { value: name }, words(name))));
    const note = h("input", { type: "text", maxlength: 300, placeholder: "A short note (optional)", "aria-label": "Note" });
    forms.push(
      stepForm([reason, note], "Record the missed deadline", () => [`${base}/overdue-record`, { reason: reason.value, note: note.value }], "The reason and the loss were recorded.", status, reload),
    );
  }
  return forms;
}

/**
 * What the operator asked a merchant for: the newest request, with its note as written.
 *
 * 運営側が加盟店に依頼したもの: いちばん新しい依頼と、書かれたままのメモ。
 */
function requestNotice(requests) {
  if (!requests || !requests.length) return null;
  const latest = requests[requests.length - 1];
  return h(
    "div",
    null,
    message("error", `You were asked for: ${latest.kinds.map(words).join(", ")} (${when(latest.at)})`),
    latest.note ? h("p", { class: "hint" }, raw(latest.note)) : null,
  );
}

/**
 * The mark of `customerCaseMark` as an element, its sentence as the tooltip; nothing without a case.
 *
 * `customerCaseMark` の印を要素にする（文はツールチップ）。case がなければ、何も出さない。
 */
function caseMark(row) {
  const mark = customerCaseMark(row);
  return mark ? h("span", { class: mark[0], title: mark[2] }, mark[1]) : null;
}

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
      ["Customer's case", found.customer_case ? customerCaseText(found.customer_case) : null],
    ]),
    h("div", { class: "row" }, steps),
  );
}

/**
 * Whether a row of a merchant's own list is one the operator asked evidence for and that is
 * still open. Example: {status: "open", asked_at: "2026-12-02T00:00:00Z"} -> true.
 *
 * 加盟店自身の一覧の行が、運営側から証拠を依頼されていて、まだ open かどうか。
 */
export function askedOfMerchant(row) {
  return row.status === "open" && Boolean(row.asked_at);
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
    h("p", { class: "hint" }, `${disputes.length} disputes of your merchant: open ones first, nearest deadline first.`),
    table(
      [
        { title: "Dispute", cell: (row) => h("a", { href: `#disputes/${row.dispute_id}` }, row.dispute_id) },
        { title: "Asked of you", cell: (row) => (askedOfMerchant(row) ? h("span", { class: "badge warn" }, "Evidence requested") : "—") },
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
    get(`/api/disputes?${apiQuery(params, ["bucket", "incomplete", "complete", "written", "customer_case", "sort", "order"])}`),
    get(`/api/disputes/summary?${apiQuery(params, ["bucket", "incomplete", "complete", "written", "customer_case"], 0)}`),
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
      { title: "Dispute", cell: (row) => lead(h("a", { href: `#disputes/${row.dispute_id}` }, row.dispute_id), `${row.reason_code} · ${words(row.category)}`, caseMark(row)) },
      { title: "Follow-up", cell: (row) => followUp(row) },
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
  const all = !bucket && !params.get("incomplete") && !params.get("complete") && !params.get("written") && !params.get("customer_case");
  fill(
    main,
    h("h2", null, "Disputes"),
    tiles([
      { label: "Open", value: count(numbers.open), href: "#disputes", on: all },
      { label: "Overdue", value: count(numbers.overdue), tone: "bad", href: address("disputes", params, { bucket: "overdue" }), on: bucket === "overdue" },
      { label: "Due in 48 hours", value: count(numbers.due_soon), tone: "warn", href: address("disputes", params, { bucket: "due_soon" }), on: bucket === "due_soon" },
      { label: "Later", value: count(numbers.later), href: address("disputes", params, { bucket: "later" }), on: bucket === "later" },
      { label: "Evidence missing", value: count(numbers.incomplete), href: address("disputes", params, { incomplete: 1, complete: null }), on: Boolean(params.get("incomplete")) },
      { label: "Evidence complete", value: count(numbers.complete), href: address("disputes", params, { complete: 1, incomplete: null }), on: Boolean(params.get("complete")) },
      { label: "Customer wrote", value: count(numbers.written), href: address("disputes", params, { written: 1 }), on: Boolean(params.get("written")) },
    ]),
    h(
      "div",
      { class: "toolbar" },
      chips([
        { label: "All", href: "#disputes", on: all },
        ...Object.entries(BUCKETS).map(([name, label]) => ({ label, href: address("disputes", params, { bucket: bucket === name ? null : name }), on: bucket === name })),
        { label: "Evidence missing", href: address("disputes", params, { incomplete: params.get("incomplete") ? null : 1, complete: null }), on: Boolean(params.get("incomplete")) },
        { label: "Evidence complete", href: address("disputes", params, { complete: params.get("complete") ? null : 1, incomplete: null }), on: Boolean(params.get("complete")) },
        { label: "Customer wrote", href: address("disputes", params, { written: params.get("written") ? null : 1 }), on: Boolean(params.get("written")) },
        // This chip carries its count: an eighth tile would not fit on one row.
        // このチップには件数を付ける: 8 つめのタイルは、1 行に収まらない。
        {
          label: `Case: fraud (${count(numbers.customer_case.fraud)})`,
          href: address("disputes", params, { customer_case: params.get("customer_case") === "fraud" ? null : "fraud" }),
          on: params.get("customer_case") === "fraud",
        },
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
      ["Card", card(transaction.card_last4)],
      ["Risk score", transaction.score === undefined ? null : `${transaction.score} (${transaction.band})`],
      ["Customer", transaction.customer_ref ? h("code", null, transaction.customer_ref) : null],
      ["Earlier purchases", history.earlier_purchases],
      ["Earlier purchases at this merchant", history.earlier_purchases_at_this_merchant],
      ["Earlier refunds", history.earlier_refunds],
      ["Case", evidence.case_id ? h("a", { href: `#cases/${evidence.case_id}` }, evidence.case_id) : null],
      ["Ring", evidence.ring_id ? h("a", { href: `#rings/${evidence.ring_id}` }, evidence.ring_id) : null],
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
 * What the customer wrote about this payment: each message with how and when it arrived, its
 * subject and its text. The text is shown as stored, so card numbers, names and contact details
 * are tokens; the first message is open, the others open on a click.
 *
 * この支払いについて、顧客が書いたもの: メッセージごとに、届いた経路と日時、件名、本文。
 * 本文は保存してあるとおりに出すので、カード番号・氏名・連絡先はトークンになっている。
 * 最初のメッセージは開いておき、ほかは押すと開く。
 */
function messagesBlock(messages) {
  if (!messages.length) return section("What the customer wrote", h("p", { class: "hint" }, "No message from the customer mentions this payment or this dispute."));
  return section(
    `What the customer wrote (${messages.length})`,
    h("p", { class: "hint" }, "As received. Card numbers, names, emails and phone numbers were replaced by tokens when the message was taken in."),
    messages.map((message, index) =>
      h(
        "details",
        { class: "customer-message", open: index === 0 },
        h("summary", null, h("span", { class: "badge" }, words(message.channel)), ` ${when(message.received_at)} — ${message.subject || "No subject"}`),
        h("pre", null, message.body),
      ),
    ),
  );
}

/**
 * The dispute agent's own judgement on a dispute whose reason is not fraud (ADR 0039): its
 * suggestion and the statements behind it, each with its sources. The statements are shown as the
 * model wrote them (not translated); the decision stays with the analyst.
 *
 * 理由が不正ではない dispute への、dispute のエージェント自身の判断（ADR 0039）: 提案と、その根拠の文と
 * 出典。文はモデルが書いたまま出す（翻訳しない）。決めるのはアナリスト。
 */
function assessmentBlock(finding) {
  if (finding.advice !== "note") return null;
  const found = finding.assessment;
  if (!found) return h("p", { class: "hint" }, "The dispute agent is writing its assessment.");
  if (found.status !== "assessed") return h("p", { class: "hint" }, `No assessment by the dispute agent: ${found.reason}`);
  const LOOK = { accept: "badge bad", contest: "badge ok", review: "badge warn" };
  return h(
    "div",
    { class: "assessment" },
    h("p", null, h("strong", null, "The dispute agent suggests: "), h("span", { class: LOOK[found.suggestion] || "badge" }, words(found.suggestion))),
    h("ul", null, found.claims.map((claim) => h("li", null, raw(claim.text), " ", h("span", { class: "hint" }, `(${claim.sources.join(", ")})`)))),
    h(
      "p",
      { class: "hint" },
      `A suggestion written with a model (${found.model}); each statement was checked against its sources` +
        (found.dropped ? `, ${found.dropped} dropped.` : ".") +
        " The decision is yours.",
    ),
  );
}

/**
 * What the dispute agent recorded from the fraud side (A2A, ADR 0039): which case confirmed the
 * fraud, on whose word, and what it means here. Nothing about the dispute was changed by it.
 *
 * dispute のエージェントが、不正の側から受けて記録したもの（A2A、ADR 0039）: どのケースが不正を確定したか、
 * 誰の判断か、ここで何を意味するか。それによって、dispute の何かが変わったわけではない。
 */
function findingsBlock(findings) {
  if (!findings || !findings.length) return null;
  return section(
    "From the fraud side",
    findings.flatMap((finding) => [
      message(
        finding.advice === "do_not_contest" ? "error" : "hint",
        finding.advice === "do_not_contest"
          ? `Case ${finding.case_id} of this customer was closed as fraud (${finding.stated_by}, ${when(finding.stated_at)}). Do not contest: accept the chargeback.`
          : `Case ${finding.case_id} of this customer was closed as fraud (${finding.stated_by}, ${when(finding.stated_at)}). Consider it before you respond.`,
      ),
      assessmentBlock(finding),
    ]),
    h("p", { class: "hint" }, "Sent by the fraud side to the dispute agent over A2A when the case was closed. The dispute's status is not changed by it."),
  );
}

/**
 * What the customer's fraud case found (ADR 0045), on the dispute's page: the sentence of
 * `customerCaseText`, red when the case was closed as fraud. It is read from the case each time,
 * so it is here for a dispute that arrived after the case was closed too.
 *
 * dispute のページに出す、顧客の fraud case が確かめたこと（ADR 0045）: `customerCaseText` の文。
 * fraud として閉じた case のときは赤。毎回 case から読むので、case を閉じたあとに届いた dispute にも出る。
 */
function customerCaseBlock(found) {
  return section(
    "The customer's fraud case",
    message(found && found.verdict === "fraud" ? "error" : "hint", customerCaseText(found)),
    h("p", { class: "hint" }, "A case is about a customer, so what it found holds for the customer's case as a whole, not for this payment alone. It is read from the case, whether the dispute arrived before or after the case was closed."),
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
 * The files that were submitted from the console for a dispute, and what became of each.
 * The server sends no file name: a file is known by what it was said to be and when it came.
 *
 * この異議に、コンソールから出されたファイルと、その結果。サーバーは、ファイル名を送らない:
 * ファイルは、何であると言われたかと、届いた時刻で区別する。
 */
function uploadsTable(uploads) {
  return table(
    [
      { title: "Submitted as", cell: (row) => words(row.declared_type) },
      { title: "File", cell: (row) => `${row.format.toUpperCase()}, ${Math.max(1, Math.round(row.size_bytes / 1024))} kB` },
      { title: "Received", cell: (row) => when(row.received_at) },
      {
        title: "Status",
        cell: (row) => {
          const [look, text] = UPLOAD_STATUS[row.status] || ["badge", words(row.status)];
          return h("div", null, h("span", { class: look }, text), row.detail ? h("p", { class: "hint" }, row.detail) : null);
        },
      },
    ],
    uploads,
    "Nothing has been submitted from the console yet.",
  );
}

/**
 * What a merchant user sees of the evidence: which kinds the dispute needs, which are on file,
 * and the form to submit a file for one of them. In: the dispute, the kinds, the uploads, the
 * element for messages and the function that draws the dispute again.
 *
 * 加盟店ユーザーに見せる、証拠の部分: 異議に必要な種類、そろっている種類、そして、ファイルを出すフォーム。
 */
function submitBlock(dispute, needed, uploads, status, reload, requests = []) {
  const kind = h(
    "select",
    { required: true, "aria-label": "What the file is" },
    [...needed.missing, ...EVIDENCE_KINDS.filter((name) => !needed.missing.includes(name))].map((name) =>
      h("option", { value: name }, `${words(name)}${needed.missing.includes(name) ? " (missing)" : ""}`),
    ),
  );
  const file = h("input", { type: "file", required: true, accept: "application/pdf,image/png,image/jpeg", "aria-label": "File" });
  const send = h("button", { type: "submit", class: "primary" }, "Submit evidence");
  const form = h(
    "form",
    {
      class: "row",
      onsubmit: async (event) => {
        event.preventDefault();
        const chosen = file.files[0];
        if (chosen.size > MAX_FILE_BYTES) {
          fill(status, message("error", "The file is larger than 5 MB."));
          return;
        }
        const path = `/api/disputes/${encodeURIComponent(dispute.dispute_id)}/evidence?declared_type=${encodeURIComponent(kind.value)}`;
        const taken = await busy(send, status, () => sendFile(path, chosen));
        if (taken) reload("The file was received. It is being read now.");
      },
    },
    kind,
    file,
    send,
  );
  const state = needed.missing.length
    ? message("error", `Still missing: ${needed.missing.map(words).join(", ")}.`)
    : message("ok", "Every required kind of evidence is on file.");
  return section(
    "Evidence",
    needed.missing.length ? requestNotice(requests) : null,
    state,
    facts([
      ["Needed for this reason", needed.required.map(words).join(", ") || "nothing listed"],
      ["On file", needed.on_file.map(words).join(", ") || "nothing yet"],
    ]),
    dispute.status === "open"
      ? h("div", null, h("p", { class: "hint" }, "PDF, PNG or JPEG, at most 5 MB. Choose what the file is, then the file."), form, status)
      : h("p", { class: "hint" }, "This dispute is no longer open, so it takes no more evidence."),
    uploadsTable(uploads),
  );
}

/**
 * One dispute. / 異議1件。
 */
async function detail(main, me, disputeId, note = "") {
  const found = await get(`/api/disputes/${encodeURIComponent(disputeId)}`);
  const dispute = found.dispute;
  const uploads = found.uploads || [];
  // While a submitted file is still being read, look again in a few seconds, as long as the
  // person is still on this dispute.
  // 出されたファイルを読んでいるあいだは、数秒後にもう一度見る。その人が、まだこの異議を開いているかぎり。
  if (uploads.some((upload) => upload.status === "received")) {
    const here = window.location.hash;
    window.setTimeout(() => {
      if (window.location.hash === here && main.isConnected) detail(main, me, disputeId, note);
    }, LOOK_AGAIN_MS);
  }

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
          if (result) reload(result.status === "not_contested" ? result.message : `Draft finished: ${words(result.status)}.`);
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
  const forms = followUpForms(me, found, status, reload);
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
    found.evidence ? customerCaseBlock(found.evidence.customer_case) : null,
    findingsBlock(found.findings),
    found.messages ? messagesBlock(found.messages) : null,
    found.evidence ? evidenceBlock(found.evidence) : null,
    found.evidence && uploads.length ? section("Submitted by the merchant from the console", uploadsTable(uploads)) : null,
    found.evidence_needed && me.permissions.includes("submit_evidence")
      ? submitBlock(dispute, found.evidence_needed, uploads, status, reload, found.evidence_requests)
      : null,
    stepsBlock(found.steps),
    found.evidence ? draftBlock(found.draft) : null,
    steps.length || submit || forms.length ? section("Next step", h("div", { class: "row" }, steps), submit, forms, status) : null,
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
