/**
 * The copilot, as a panel at the side of every screen.
 *
 * What the panel shows is what the server checked, in the server's own split:
 *
 *   statements   sentences whose records, numbers and tokens were found in what the copilot
 *                looked up; each is shown with the name of what it was found in
 *   dropped      sentences that could not be confirmed; shown apart, marked as not confirmed
 *   proposal     the draft of a privileged action. Nothing exists yet. The person reads the
 *                evidence, the impact and the approvals it would need, may rewrite the reason,
 *                and sends it with a button through the normal API. The copilot has no way to
 *                send it, approve it or run it.
 *
 * コパイロット。どの画面の横にも出せる、ひとかたまりの欄。
 *
 * 欄に出すのは、サーバーが確かめたもの。分け方も、サーバーのまま:
 *
 *   statements   出てくる記録・数字・トークンが、コパイロットの調べた結果の中に見つかった文。
 *                どの結果にあったかの名前を付けて見せる
 *   dropped      確かめられなかった文。別の場所に、「未確認」と分かる形で見せる
 *   proposal     特権操作の下書き。まだ何も存在しない。本人が、証拠・影響・必要な承認を読み、
 *                必要なら理由を書き直して、ボタンで、通常の API から送る。コパイロットには、
 *                送る手段も、承認する手段も、実行する手段もない。
 */

import { newKey, post } from "./api.js";
import { actionCard, sendProposal } from "./actions.js";
import { busy, fill, h, icon, message, raw } from "./dom.js";
import { plain, words } from "./format.js";
import { currentLanguage, t } from "./i18n.js";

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

// Questions that fit what the conversation is about; they are offered until the first question is asked.
// 会話の対象に合う質問。最初の質問をするまで、候補として出す。
const STARTERS = {
  case: ["Why is this case here?", "Is this customer part of a fraud ring?", "What should I check before closing this case?"],
  dispute: ["What evidence is missing for this dispute?", "Draft the response with citations.", "When is the response due, and what does the policy ask for?"],
};

// What each lookup is called on screen. / それぞれの調べものを、画面で何と呼ぶか。
const LOOKUPS = {
  lookup_transaction: "Transaction record",
  device_history: "Device history",
  merchant_profile: "Merchant profile",
  dispute_status: "Dispute record",
  deadlines_at_risk: "Dispute deadlines",
  find_rings: "Fraud rings",
  search_knowledge: "Policies and documents",
  draft_representment: "Drafted response",
  prepare_action: "Draft proposal",
};

// The conversation lives in memory of the page only: it ends with a reload, and the server
// keeps what was said (checked text only). The panel is built once per conversation and kept
// while the person works on other screens, so an answer that arrives meanwhile is there.
// 会話は、ページのメモリの中にだけある: 再読み込みで終わる。話した内容（検査済みの文だけ）は、サーバーが保存する。
// 欄は、会話ごとに1回だけ作り、本人がほかの画面で作業している間も取っておく。
// だから、その間に届いた答えは、そのまま出ている。
let conversationId = null;
let subject = "";
let panel = null;
let generation = 0;
let drawer = null;
let person = null;

/**
 * The name of a source label on screen.
 * Example: ("T1", [{source: "T1", tool: "merchant_profile"}]) -> "Merchant profile"; "Q" -> "Your question".
 *
 * 出どころのラベルを、画面での名前にする。
 */
export function sourceName(label, tools) {
  if (label === "Q") return "Your question";
  const found = (tools || []).find((tool) => tool.source === label);
  return found ? LOOKUPS[found.tool] || words(found.tool) : label;
}

/**
 * The draft of a privileged action with the button that sends it for approval.
 * The idempotency key is made here, once per draft, so a double click creates one proposal.
 *
 * 特権操作の下書きと、それを承認に回すボタン。
 * 冪等性キーは、ここで、下書きごとに1回だけ作る。だから、2回押しても、提案は1つ。
 */
function proposalBlock(proposal) {
  const key = newKey();
  const reason = h("textarea", { rows: 3, maxlength: 500, required: true, "aria-label": "Reason of the proposal" });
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
    h(
      "li",
      null,
      raw(statement.text),
      " ",
      [...new Set(statement.sources.map((source) => sourceName(source, reply.tools)))].map((name) => h("span", { class: "source" }, name)),
    ),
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
          h("ul", null, reply.tools.map((tool) => h("li", null, h("span", { class: "source" }, sourceName(tool.source, reply.tools)), ` ${plain(tool.arguments)}`))),
        )
      : null,
  );
}

/**
 * Build the panel of the current conversation: what it is about, what was said, the question
 * box. Until the first question, questions to start with are offered: those that fit the subject,
 * or the sample questions when there is none.
 *
 * いまの会話の欄を作る: 何についての会話か、話した内容、質問の欄。最初の質問までは、始めるための質問を
 * 候補として出す: 対象に合うもの。対象がなければ、サンプルの質問。
 */
function build() {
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
    starters.remove();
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
    add(h("div", { class: "bubble asked" }, h("p", null, raw(question))));
    input.value = "";
    const body = {
      message: question,
      ...(conversationId ? { conversation_id: conversationId } : {}),
      ...(subject ? { subject } : {}),
      language: currentLanguage(),
    };
    const reply = await busy(send, status, () => post("/api/chat", body));
    if (!reply || turn !== generation) return;
    conversationId = reply.conversation_id || conversationId;
    add(replyBlock(reply));
  }

  const fitting = STARTERS[subject.split(":")[0]];
  const offered = fitting ? fitting.map((text) => [text, text]) : SAMPLES;
  const starters = h(
    "div",
    { class: "starters" },
    h("p", { class: "hint" }, fitting ? "Questions to start with" : "Examples"),
    offered.map(([name, text]) =>
      h("button", { type: "button", class: fitting ? "starter" : "small", onclick: () => { input.value = t(text); input.focus(); } }, name),
    ),
  );
  log.append(starters);
  return h(
    "div",
    { class: "chat" },
    h(
      "header",
      { class: "chat-head" },
      h("h2", null, "Copilot"),
      h("button", { type: "button", class: "small", onclick: () => open("") }, "New conversation"),
      h("button", { type: "button", class: "small plain", "aria-label": "Close the copilot", onclick: close }, icon("close")),
    ),
    subject ? h("p", { class: "context" }, `About ${subject.replace(":", " ")}`) : null,
    h("p", { class: "hint" }, "Reads records as you and changes nothing. An action comes back as a draft for you to send."),
    log,
    h(
      "form",
      { class: "ask", onsubmit: ask },
      input,
      h("div", { class: "row" }, send, h("span", { class: "hint" }, "Esc closes the copilot")),
      status,
    ),
  );
}

/**
 * Give the copilot its place on the page. In: the element at the side of the screens, the logged-in person.
 *
 * コパイロットに、ページの中の居場所を与える。入力: 画面の横の要素と、ログインしている人。
 */
export function mount(element, me) {
  drawer = element;
  person = me;
}

/**
 * Whether this person has the copilot at all. / この人が、そもそもコパイロットを使えるか。
 */
export function available() {
  return Boolean(drawer && person && person.permissions.includes("use_copilot"));
}

/**
 * Show the panel. With `about` ("case:18321", "dispute:CB-77812", or "" for none) a different
 * subject starts a new conversation, because a conversation belongs to one subject; without it
 * the current conversation is shown again.
 *
 * 欄を出す。`about`（"case:18321"、"dispute:CB-77812"、なければ ""）を渡したとき、対象が変われば、新しい会話を始める
 * （会話は1つの対象に属するため）。渡さなければ、いまの会話をもう一度出す。
 */
export function open(about) {
  if (!available()) return;
  if (about !== undefined && about !== subject) {
    forget();
    subject = about;
  } else if (about === "" && panel) {
    forget();
  }
  if (!panel) panel = build();
  fill(drawer, panel);
  drawer.hidden = false;
  document.body.classList.add("with-copilot");
  const box = drawer.querySelector("textarea");
  if (box) box.focus();
}

/**
 * Hide the panel; the conversation is kept. / 欄を隠す。会話は残す。
 */
export function close() {
  if (!drawer) return;
  drawer.hidden = true;
  document.body.classList.remove("with-copilot");
}

/**
 * Show the panel when it is hidden, hide it when it is shown. / 欄が隠れていれば出し、出ていれば隠す。
 */
export function toggle() {
  if (drawer && drawer.hidden) open();
  else close();
}

/**
 * Forget the conversation: a new one is started, or the person logs out and the next person at
 * this browser must not see it.
 *
 * 会話を忘れる: 新しい会話を始めるとき。または、ログアウトのとき（同じブラウザを次に使う人に見せないため）。
 */
export function forget() {
  conversationId = null;
  subject = "";
  panel = null;
  generation += 1;
}

/**
 * Take the copilot off the page (on logout). / コパイロットを、ページから外す（ログアウトのとき）。
 */
export function unmount() {
  forget();
  if (drawer) fill(drawer);
  document.body.classList.remove("with-copilot");
  drawer = null;
  person = null;
}
