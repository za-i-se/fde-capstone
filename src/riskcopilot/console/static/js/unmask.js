/**
 * Showing the clear value behind a token, for at most five minutes.
 *
 * The server decides whether the person may see the value and writes the audit row (policy
 * POL-009); the console only asks, with a reason. What the console adds is the other half of
 * the policy: the value leaves the screen by itself. It lives in one text node and nowhere
 * else (no storage, no variable that outlasts the timer), and it is removed when the time is
 * up, when the person hides it, when they go to another screen and when they log out.
 *
 * トークンの裏の平文の値を、最長 5 分だけ見せる。
 *
 * 見せてよいかを決め、監査ログに書くのは、サーバー（ポリシー POL-009）。コンソールは、理由を付けて頼むだけ。
 * コンソールが受け持つのは、ポリシーの残り半分: 値が、ひとりでに画面から消えること。値は、テキストのノード
 * 1つにだけ入れ、ほかのどこにも置かない（保存しない。タイマーより長生きする変数にも入れない）。
 * 時間が来たとき、本人が隠したとき、ほかの画面に移ったとき、ログアウトしたときに、取り除く。
 */

import { post } from "./api.js";
import { remainingMs } from "./format.js";
import { busy, fill, h } from "./dom.js";

const shown = new Set();

/**
 * Remove every clear value that is on screen now. Called on navigation and on logout.
 *
 * いま画面に出ている平文の値を、すべて取り除く。画面を移るときと、ログアウトのときに呼ぶ。
 */
export function hideAll() {
  for (const hide of [...shown]) hide();
}

/**
 * A token with a button that asks to see its clear value.
 * In: the token, and the case the person is working on (sent with the request; may be null).
 * Out: an element. Example: tokenChip("EML_kksldrblqbtih2vj", 18321).
 *
 * トークンと、その平文の値を見る依頼のボタン。
 * 入力: トークンと、本人が作業しているケース（依頼に付けて送る。なくてもよい）。
 */
export function tokenChip(token, caseId = null) {
  const box = h("span", { class: "token" });

  /**
   * The resting state: the token and the button. / 何もしていない状態: トークンとボタン。
   */
  function masked() {
    fill(box, h("code", null, token), h("button", { type: "button", class: "small", onclick: ask }, "Show"));
  }

  /**
   * Ask for the reason, which the policy requires and the audit log keeps.
   *
   * 理由を尋ねる。理由は、ポリシーが求め、監査ログに残る。
   */
  function ask() {
    const reason = h("input", {
      type: "text",
      required: true,
      maxlength: 300,
      placeholder: "Reason (kept in the audit log)",
      "aria-label": `Reason for showing ${token}`,
    });
    const send = h("button", { type: "submit", class: "small primary" }, "Show for 5 minutes");
    const status = h("span", { class: "inline-status" });
    const form = h(
      "form",
      {
        class: "inline-form",
        onsubmit: async (event) => {
          event.preventDefault();
          const body = { token, reason: reason.value, ...(caseId ? { case_id: caseId } : {}) };
          const answer = await busy(send, status, () => post("/api/unmask", body));
          if (answer) reveal(answer.value, answer.expires_at);
        },
      },
      h("code", null, token),
      reason,
      send,
      h("button", { type: "button", class: "small", onclick: masked }, "Cancel"),
      status,
    );
    fill(box, form);
    reason.focus();
  }

  /**
   * Show the value until the time is up, with a count-down and a button to hide it at once.
   *
   * 時間が来るまで値を見せる。残り時間と、すぐに隠すボタンを付ける。
   */
  function reveal(value, expiresAt) {
    const left = remainingMs(expiresAt, Date.now());
    const until = Date.now() + left;
    const clock = h("span", { class: "countdown" });

    /**
     * Write the remaining time. / 残り時間を書く。
     */
    function tick() {
      const seconds = Math.max(0, Math.round((until - Date.now()) / 1000));
      fill(clock, `hidden in ${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`);
    }

    /**
     * Take the value off the screen and stop the timers. / 値を画面から消し、タイマーを止める。
     */
    function hide() {
      clearTimeout(timeout);
      clearInterval(interval);
      shown.delete(hide);
      masked();
    }

    const timeout = setTimeout(hide, left);
    const interval = setInterval(tick, 1000);
    shown.add(hide);
    tick();
    fill(
      box,
      h("code", null, token),
      h("strong", { class: "clear-value" }, value),
      clock,
      h("button", { type: "button", class: "small", onclick: hide }, "Hide now"),
    );
  }

  masked();
  return box;
}
