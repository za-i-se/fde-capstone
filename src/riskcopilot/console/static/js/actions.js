/**
 * Privileged actions: the approval queue, the latest actions, one action, and the proposal form.
 *
 * The console shows buttons by what the person's roles allow at the moment, but that is only
 * to keep the screen tidy. Whether a proposal, an approval or an execution happens is decided
 * by the server and the database at every call; a button that should not have been there gets
 * a refusal, and the refusal is in the audit log.
 *
 * 特権操作: 承認キュー、最近の操作、操作1件、提案のフォーム。
 *
 * コンソールは、その時点で本人の役割が許していることに合わせてボタンを出す。ただし、それは画面を整えるためだけ。
 * 提案・承認・実行が起きるかどうかは、呼び出しのたびに、サーバーとデータベースが決める。出るべきでなかった
 * ボタンを押しても、断られ、断ったことが監査ログに残る。
 */

import { get, newKey, post } from "./api.js";
import { busy, chips, facts, fill, h, lead, message, moment, section, table } from "./dom.js";
import { money, plain, shortWhen, when, words } from "./format.js";
import { address } from "./listing.js";
import { referenceLink } from "./reference.js";

// Which action types each permission lets a person propose (the server's table decides; this
// one only fills the list of the form).
// それぞれの権限で、どの種類の操作を提案できるか（決めるのはサーバーの表。これは、フォームの選択肢を作るだけ）。
const PROPOSABLE = {
  propose_payout_hold: ["payout_hold"],
  propose_block: ["block_card", "block_account", "block_merchant"],
  propose_refund: ["refund"],
  propose_representment: ["representment"],
};

/**
 * The action types this person may propose. Example: a fraud analyst -> payout_hold and the three blocks.
 *
 * この人が提案できる操作の種類。
 */
export function proposable(me) {
  return Object.entries(PROPOSABLE).flatMap(([permission, types]) =>
    me.permissions.includes(permission) ? types : [],
  );
}

/**
 * Send a proposal for approval. In: the proposal (type, target, reason, and where they apply
 * amount, days, case) and the idempotency key of the form. Out: the stored action.
 *
 * 提案を、承認に回す。入力: 提案と、そのフォームの冪等性キー。出力: 保存された操作。
 */
export function sendProposal(proposal, key) {
  const body = { action_type: proposal.action_type, target: proposal.target, reason: proposal.reason };
  if (proposal.amount !== null && proposal.amount !== undefined && proposal.amount !== "") {
    body.amount = String(proposal.amount);
  }
  if (proposal.days) body.days = Number(proposal.days);
  if (proposal.case_id) body.case_id = Number(proposal.case_id);
  return post("/api/actions", body, { "Idempotency-Key": key });
}

/**
 * What an action is called. An action that takes another one back is named as that.
 * Example: a payout hold -> "Payout hold"; its reversal -> "Reversal of payout hold".
 *
 * 操作の呼び名。別の操作を元に戻す操作は、そうと分かる名前にする。
 */
export function actionName(action) {
  const name = words(action.action_type);
  return action.reverses ? `Reversal of ${name.toLowerCase()}` : name;
}

/**
 * What approvals an action needs, as a sentence. Example: "2 approvals, one of them level 2".
 *
 * 操作に必要な承認を、文にする。
 */
function needs(action) {
  const count = `${action.required_approvals} approval${action.required_approvals === 1 ? "" : "s"}`;
  return action.requires_level2 ? `${count}, one of them level 2` : count;
}

/**
 * Everything an approver needs to judge an action: what, why, on what evidence, with what
 * impact, how it is taken back, and which approvals it needs. Works for a stored action and
 * for the copilot's draft of one.
 *
 * 承認者が操作を判断するために必要なものすべて: 何を、なぜ、どの証拠で、どんな影響で、どう取り消すか、
 * どの承認が要るか。保存された操作にも、コパイロットの下書きにも使う。
 */
export function actionCard(action) {
  const title = `${actionName(action)} on ${action.target}`;
  const status = action.status && action.status !== "not_created" ? action.status : "draft";
  const impact = Object.entries(action.impact || {}).map(([name, value]) => [words(name), plain(value)]);
  const decisions = (action.decisions || []).map((decision) =>
    h(
      "li",
      null,
      `${decision.approver} ${decision.decision} (level ${decision.level}) at ${when(decision.decided_at)}`,
      decision.comment ? ` — ${decision.comment}` : "",
    ),
  );
  return h(
    "article",
    { class: "card" },
    h("header", null, h("h4", null, title), h("span", { class: `badge status-${status}` }, words(status))),
    facts([
      ["Amount", money(action.amount)],
      ["Days", action.days],
      ["Reason", action.reason],
      ["Requested by", action.requested_by],
      ["Needs", needs(action)],
      ["Basis", action.approval_basis],
      ["Approved by", (action.approved_by || []).join(", ")],
      ["Case", action.case_id ? h("a", { href: `#cases/${action.case_id}` }, action.case_id) : null],
      ["Reverses", action.reverses ? h("a", { href: `#actions/${action.reverses}` }, action.reverses) : null],
      ["Execution reference", action.execution_ref],
      ["Proposed", when(action.proposed_at)],
      ["Verified", when(action.verified_at)],
    ]),
    h("h5", null, "Evidence"),
    h("ul", { class: "refs" }, (action.evidence || []).map((reference) => h("li", null, referenceLink(reference)))),
    h("h5", null, "Impact"),
    facts(impact),
    h("h5", null, "How it is taken back"),
    h("p", null, action.rollback_plan),
    decisions.length ? [h("h5", null, "Decisions"), h("ul", null, decisions)] : null,
    action.policy_version ? h("p", { class: "hint" }, `Approval limits in force: ${action.policy_version}.`) : null,
  );
}

/**
 * One waiting proposal with the approver's comment field and the two decisions.
 *
 * 判断を待っている提案1件と、承認者のコメント欄、2つの判断のボタン。
 */
function waitingCard(action, reload) {
  const comment = h("input", {
    type: "text",
    maxlength: 500,
    placeholder: "Comment (required to reject)",
    "aria-label": "Comment",
  });
  const status = h("div");

  /**
   * Send the decision and load the queue again. / 判断を送り、キューを読み直す。
   */
  async function decide(button, approving) {
    const path = approving ? `/api/actions/${action.action_id}/approve` : `/api/actions/${action.action_id}/reject`;
    const decided = await busy(button, status, () => post(path, { comment: comment.value }));
    if (decided) reload(`${actionName(action)} on ${action.target}: ${approving ? "approval recorded" : "rejected"} (now ${decided.status}).`);
  }

  const approve = h("button", { type: "button", class: "primary", onclick: () => decide(approve, true) }, "Approve");
  const reject = h("button", { type: "button", class: "danger", onclick: () => decide(reject, false) }, "Reject");
  return h("div", { class: "decision" }, actionCard(action), h("div", { class: "row" }, comment, approve, reject), status);
}

/**
 * The form for a new proposal. The idempotency key belongs to the form, so a double click sends one proposal.
 *
 * 新しい提案のフォーム。冪等性キーはフォームに付くので、2回押しても、提案は1つ。
 */
function proposalForm(types, reload) {
  let key = newKey();
  const type = h("select", { "aria-label": "Action type" }, types.map((name) => h("option", { value: name }, words(name))));
  const target = h("input", { type: "text", required: true, maxlength: 64, placeholder: "M-20431, CB-77812, PAN_… or T-…" });
  const amount = h("input", { type: "text", inputmode: "decimal", placeholder: "optional" });
  const days = h("input", { type: "number", min: 1, max: 365, placeholder: "optional" });
  const caseId = h("input", { type: "number", min: 1, placeholder: "optional" });
  const reason = h("input", { type: "text", required: true, maxlength: 500, placeholder: "Why (no personal or card data)" });
  const send = h("button", { type: "submit", class: "primary" }, "Send for approval");
  const status = h("div");
  return h(
    "form",
    {
      class: "form-grid",
      onsubmit: async (event) => {
        event.preventDefault();
        const proposal = {
          action_type: type.value,
          target: target.value.trim(),
          reason: reason.value,
          amount: amount.value.trim(),
          days: days.value,
          case_id: caseId.value,
        };
        const stored = await busy(send, status, () => sendProposal(proposal, key));
        if (stored) {
          key = newKey();
          reload(`Proposed ${words(stored.action_type)} on ${stored.target}. It needs ${needs(stored)}.`);
        }
      },
    },
    h("label", null, "Type", type),
    h("label", null, "Target", target),
    h("label", null, "Amount", amount),
    h("label", null, "Days", days),
    h("label", null, "Case", caseId),
    h("label", { class: "wide" }, "Reason", reason),
    h("div", { class: "wide row" }, send),
    h("div", { class: "wide" }, status),
  );
}

/**
 * One action in full, with the steps that are open now: run it once it is approved, or propose to take it back.
 *
 * 操作1件の全体と、いま開いている手順: 承認済みなら実行、確認済みなら取り消しの提案。
 */
async function detail(main, me, actionId) {
  const action = await get(`/api/actions/${encodeURIComponent(actionId)}`);
  const status = h("div");
  const mayAct = proposable(me).includes(action.action_type) || me.permissions.includes("approve_single");
  const steps = [];
  if (mayAct && (action.status === "approved" || action.status === "executed")) {
    const run = h(
      "button",
      {
        type: "button",
        class: "primary",
        onclick: async () => {
          const done = await busy(run, status, () => post(`/api/actions/${action.action_id}/run`));
          if (!done) return;
          await detail(main, me, actionId);
          const problems = done.verification_problems || [];
          main.prepend(
            problems.length
              ? message("error", `Executed, but the check found a difference: ${problems.join(" ")}`)
              : message("ok", `Executed and verified (${done.execution_ref}).`),
          );
        },
      },
      "Execute",
    );
    steps.push(run, h("span", { class: "hint" }, "Prototype: the payment systems behind this button are simulated."));
  }
  if (proposable(me).includes(action.action_type) && action.status === "verified" && !action.reverses) {
    let key = newKey();
    const reason = h("input", { type: "text", required: true, maxlength: 500, placeholder: "Why it is taken back" });
    const send = h("button", { type: "submit" }, "Propose to take it back");
    steps.push(
      h(
        "form",
        {
          class: "row",
          onsubmit: async (event) => {
            event.preventDefault();
            const path = `/api/actions/${action.action_id}/reverse`;
            const stored = await busy(send, status, () => post(path, { reason: reason.value }, { "Idempotency-Key": key }));
            if (stored) {
              key = newKey();
              location.hash = `#actions/${stored.action_id}`;
            }
          },
        },
        reason,
        send,
      ),
    );
  }
  fill(
    main,
    h("p", { class: "crumb" }, h("a", { href: "#actions" }, "← Approvals")),
    actionCard(action),
    steps.length ? h("div", { class: "row" }, steps) : null,
    status,
  );
}

const STATUSES = ["proposed", "approved", "verified", "rejected", "reversed"];

/**
 * The approvals screen. In: the element to draw into, the logged-in person, the rest of the
 * address, the list state from the address, and a message to show on top.
 *
 * 承認の画面。入力: 描く先の要素、ログインしている人、アドレスの残りの部分、アドレスの中の一覧の状態、
 * 上に出すメッセージ。
 */
export async function render(main, me, [actionId] = [], params = new URLSearchParams(), note = "") {
  if (actionId) return detail(main, me, actionId);

  /**
   * Draw the screen again with a message on top. / メッセージを上に付けて、画面を描き直す。
   */
  const reload = (text) => render(main, me, [], params, text);
  const blocks = [h("h2", null, "Approvals"), note ? message("ok", note) : null];
  if (me.permissions.includes("approve_single")) {
    const waiting = await get("/api/actions?waiting=true");
    blocks.push(
      section(
        `Waiting for your decision (${waiting.length})`,
        waiting.length
          ? waiting.map((action) => waitingCard(action, reload))
          : h("p", { class: "hint" }, "Nothing is waiting for you. Proposals you made yourself are never shown here."),
      ),
    );
  }
  const types = proposable(me);
  if (types.length) {
    blocks.push(h("details", { class: "block" }, h("summary", null, "New proposal"), proposalForm(types, reload)));
  }
  const status = STATUSES.includes(params.get("status")) ? params.get("status") : "";
  const listed = await get(`/api/actions?limit=200${status ? `&status=${status}` : ""}`);
  blocks.push(
    section(
      "All actions",
      h(
        "div",
        { class: "toolbar" },
        chips([
          { label: "All", href: "#actions", on: !status },
          ...STATUSES.map((name) => ({ label: words(name), href: address("actions", params, { status: status === name ? null : name }), on: status === name })),
        ]),
        h("span", { class: "hint" }, `${listed.length} shown, newest first.`),
      ),
      table(
        [
          { title: "Action", cell: (row) => lead(h("a", { href: `#actions/${row.action_id}` }, actionName(row)), h("code", null, row.target)) },
          { title: "Amount", class: "number strong", cell: (row) => money(row.amount) },
          { title: "Status", cell: (row) => h("span", { class: `badge status-${row.status}` }, words(row.status)) },
          { title: "Requested by", cell: (row) => h("span", { class: "person" }, row.requested_by) },
          { title: "Approved by", cell: (row) => (row.approved_by || []).map((who) => h("span", { class: "person" }, who)) },
          { title: "Proposed", cell: (row) => moment(shortWhen(row.proposed_at), when(row.proposed_at)) },
        ],
        listed,
        "No action matches.",
      ),
    ),
  );
  fill(main, blocks);
  return undefined;
}
