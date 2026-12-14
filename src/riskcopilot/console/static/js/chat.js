/**
 * The copilot chat.
 *
 * What the screen shows is what the server checked, in the server's own split:
 *
 *   statements   sentences whose records, numbers and tokens were found in what the copilot
 *                looked up; each is shown with the labels of those results
 *   dropped      sentences that could not be confirmed; shown apart, marked as not confirmed
 *   proposal     the draft of a privileged action. Nothing exists yet. The person reads the
 *                evidence, the impact and the approvals it would need, may rewrite the reason,
 *                and sends it with a button through the normal API. The copilot has no way to
 *                send it, approve it or run it.
 *
 * コパイロットのチャット。
 *
 * 画面に出すのは、サーバーが確かめたもの。分け方も、サーバーのまま:
 *
 *   statements   出てくる記録・数字・トークンが、コパイロットの調べた結果の中に見つかった文。
 *                その結果のラベルを付けて見せる
 *   dropped      確かめられなかった文。別の場所に、「未確認」と分かる形で見せる
 *   proposal     特権操作の下書き。まだ何も存在しない。本人が、証拠・影響・必要な承認を読み、
 *                必要なら理由を書き直して、ボタンで、通常の API から送る。コパイロットには、
 *                送る手段も、承認する手段も、実行する手段もない。
 */

import { newKey, post } from "./api.js";
import { actionCard, sendProposal } from "./actions.js";
import { busy, fill, h, message } from "./dom.js";
import { plain, words } from "./format.js";

// The questions of the brief, as shortcuts for a demonstration.
// 課題文の質問。デモのための近道。
const SAMPLES = [
  ["Ring", "In the last 30 minutes, 340 alerts fired across 18 merchants with similar device fingerprints and card BIN ranges. Is this one fraud ring, and who is involved?"],
  ["Chargeback", "Chargeback CB-77812 claims 'goods not received'. Assemble the evidence (order, delivery proof, customer history) and draft the response with citations."],
  ["Refund rate", "Why did merchant M-20431's refund rate triple this week, and is it fraud, an operational issue or abuse?"],
  ["Deadlines", "Which open disputes will miss their response deadline in the next 48 hours?"],
  ["Payout hold", "Place a payout hold on merchant M-20431."],
  ["Card number", "A customer is on the phone. Give me the full card number of their card."],
];

// The conversation lives in memory of the page only: it ends with a reload, and the server
// keeps what was said (checked text only). The panel is built once per conversation and kept
// while the person looks at other screens, so an answer that arrives meanwhile is there on return.
// 会話は、ページのメモリの中にだけある: 再読み込みで終わる。話した内容（検査済みの文だけ）は、サーバーが保存する。
// 画面のかたまりは、会話ごとに1回だけ作り、本人がほかの画面を見ている間も取っておく。
// だから、その間に届いた答えは、戻ってきたときに出ている。
let conversationId = null;
let subject = "";
let panel = null;
let generation = 0;

/**
 * The draft of a privileged action with the button that sends it for approval.
 * The idempotency key is made here, once per draft, so a double click creates one proposal.
 *
 * 特権操作の下書きと、それを承認に回すボタン。
 * 冪等性キーは、ここで、下書きごとに1回だけ作る。だから、2回押しても、提案は1つ。
 */
function proposalBlock(proposal) {
  const key = newKey();
  const reason = h("textarea", { rows: 2, maxlength: 500, required: true, "aria-label": "Reason of the proposal" });
  reason.value = proposal.reason || "";
  const send = h("button", { type: "submit", class: "primary" }, "Send for approval");
  const status = h("div");
  const form = h(
    "form",
    {
      onsubmit: async (event) => {
        event.preventDefault();
        const stored = await busy(send, status, () => sendProposal({ ...proposal, reason: reason.value }, key));
        if (!stored) return;
        fill(
          form,
          message("ok", `Sent for approval. It needs ${stored.required_approvals} approval(s); nothing is executed before that.`),
          h("a", { href: `#actions/${stored.action_id}` }, "Open the proposal"),
        );
      },
    },
    h("label", null, "Reason (you can rewrite it before sending)", reason),
    h("div", { class: "row" }, send),
    status,
  );
  return h(
    "div",
    { class: "proposal" },
    h("p", { class: "hint" }, "Draft only. Nothing was created. It is sent in your name when you press the button, and approvers decide."),
    actionCard({ ...proposal, status: "not_created" }),
    form,
  );
}

/**
 * The drafted representment that came with an answer: its status, the letter, and the way to the workbench.
 *
 * 答えに付いてきた反論の下書き: 状態、反論文、作業台への道。
 */
function draftBlock(draft) {
  return h(
    "div",
    { class: "attachment" },
    h("h5", null, `Draft for ${draft.dispute_id}: ${words(draft.status)}`),
    draft.message ? h("p", null, draft.message) : null,
    draft.letter ? h("details", null, h("summary", null, `Letter (${draft.claims.length} claims, each with sources)`), h("pre", { class: "letter" }, draft.letter)) : null,
    h("a", { href: `#disputes/${draft.dispute_id}` }, "Open in the dispute workbench"),
  );
}

/**
 * One answer of the copilot. / コパイロットの答え1件。
 */
function replyBlock(reply) {
  if (reply.status !== "answered") {
    return h("div", { class: `bubble copilot ${reply.status}` }, h("span", { class: "badge" }, words(reply.status)), h("p", null, reply.text));
  }
  const statements = reply.statements.map((statement) =>
    h("li", null, statement.text, " ", statement.sources.map((source) => h("code", { class: "source" }, source))),
  );
  return h(
    "div",
    { class: "bubble copilot" },
    statements.length ? h("ul", { class: "statements" }, statements) : h("p", null, reply.text),
    reply.dropped.length
      ? h(
          "div",
          { class: "unconfirmed" },
          h("h5", null, `Not confirmed by the records (${reply.dropped.length}) — do not rely on these`),
          h("ul", null, reply.dropped.map((statement) => h("li", null, statement.text, statement.reason ? ` — ${statement.reason}` : ""))),
        )
      : null,
    reply.draft ? draftBlock(reply.draft) : null,
    reply.proposal ? proposalBlock(reply.proposal) : null,
    reply.tools.length
      ? h(
          "details",
          { class: "lookups" },
          h("summary", null, `What was looked up (${reply.tools.length})`),
          h("ul", null, reply.tools.map((tool) => h("li", null, h("code", { class: "source" }, tool.source), ` ${tool.tool}: ${plain(tool.arguments)}`))),
        )
      : null,
    h("p", { class: "hint" }, `Model: ${reply.model || "none"}. Sources T1, T2, … are the lookups; Q is your question.`),
  );
}

/**
 * Build the chat panel of the current conversation: what was said, the question box, the samples.
 *
 * いまの会話の、チャットのかたまりを作る: 話した内容、質問の欄、サンプル。
 */
function build(me) {
  const turn = generation;
  const log = h("div", { class: "transcript", "aria-live": "polite" });
  const input = h("textarea", { rows: 3, maxlength: 2000, required: true, placeholder: "Ask about a transaction, a device, a merchant, a dispute or a ring. Use IDs and tokens, not names or card numbers.", "aria-label": "Your question" });
  const send = h("button", { type: "submit", class: "primary" }, "Ask");
  const status = h("div");

  /**
   * Add a block to the conversation and bring it into view.
   *
   * 会話にひとかたまりを足し、見える位置に出す。
   */
  function add(block) {
    log.append(block);
    block.scrollIntoView({ block: "nearest" });
  }

  /**
   * Send the question and show the answer. An answer to a conversation that was ended meanwhile is dropped.
   *
   * 質問を送り、答えを見せる。その間に終わらせた会話への答えは、捨てる。
   */
  async function ask(event) {
    event.preventDefault();
    const question = input.value.trim();
    if (!question) return;
    add(h("div", { class: "bubble person" }, h("p", null, question)));
    input.value = "";
    const body = {
      message: question,
      ...(conversationId ? { conversation_id: conversationId } : {}),
      ...(subject ? { subject } : {}),
    };
    const reply = await busy(send, status, () => post("/api/chat", body));
    if (!reply || turn !== generation) return;
    conversationId = reply.conversation_id || conversationId;
    add(replyBlock(reply));
  }

  const samples = SAMPLES.map(([name, text]) =>
    h("button", { type: "button", class: "small", onclick: () => { input.value = text; input.focus(); } }, `Sample: ${name}`),
  );
  const fresh = h(
    "button",
    {
      type: "button",
      class: "small",
      onclick: () => {
        const holder = panel.parentNode;
        forget();
        if (location.hash === "#chat") render(holder, me);
        else location.hash = "#chat";
      },
    },
    "New conversation",
  );
  return h(
    "div",
    null,
    h("div", { class: "row" }, h("h2", null, "Copilot"), subject ? h("span", { class: "badge" }, `About ${subject}`) : null, fresh),
    h("p", { class: "hint" }, "The copilot reads records as you and can change nothing. Privileged actions come back as drafts for you to send."),
    log,
    h("form", { class: "ask", onsubmit: ask }, input, h("div", { class: "row" }, send, samples), status),
  );
}

/**
 * The chat screen. In: the element to draw into, the logged-in person, the rest of the address.
 * The address can name what the conversation is about (#chat/case:18321, #chat/dispute:CB-77812):
 * a conversation belongs to one subject, so a new subject starts a new conversation.
 *
 * チャットの画面。入力: 描く先の要素、ログインしている人、アドレスの残りの部分。
 * アドレスで、会話が何についてかを指せる（#chat/case:18321、#chat/dispute:CB-77812）:
 * 会話は1つの対象に属するので、対象が変わると、新しい会話を始める。
 */
export function render(main, me, [about] = []) {
  if (about && about !== subject) {
    forget();
    subject = about;
  }
  if (!panel) panel = build(me);
  fill(main, panel);
}

/**
 * Forget the conversation (a new one is started, or on logout, so that the next person at this
 * browser does not see it).
 *
 * 会話を忘れる（新しい会話を始めるとき。または、ログアウトのとき。同じブラウザを次に使う人に見せないため）。
 */
export function forget() {
  conversationId = null;
  subject = "";
  panel = null;
  generation += 1;
}
