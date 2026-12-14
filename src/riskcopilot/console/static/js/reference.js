/**
 * What the codes on screen mean, in words, and references shown as things a person can open.
 *
 * The meanings of the reason codes come from the server (the scoring code owns them), once after
 * login. Until they arrive, or for a code the server does not know, the code itself is shown as words.
 *
 * 画面に出るコードの意味を、言葉で。そして、参照を、人が開ける形で見せる。
 *
 * 理由コードの意味は、サーバーから取る（持ち主は、採点のコード）。ログインのあとに1回だけ。
 * 届くまでの間や、サーバーが知らないコードは、コードそのものを言葉にして見せる。
 */

import { get } from "./api.js";
import { h } from "./dom.js";
import { describeReference, words } from "./format.js";

let reasons = {};

/**
 * Fetch the meanings of the codes. A failure leaves the console working with the codes as words.
 *
 * コードの意味を取ってくる。失敗しても、コンソールは、コードを言葉にして動き続ける。
 */
export async function load() {
  try {
    reasons = (await get("/api/reference")).reasons || {};
  } catch {
    reasons = {};
  }
}

/**
 * Forget the meanings (on logout). / コードの意味を忘れる（ログアウトのとき）。
 */
export function clear() {
  reasons = {};
}

/**
 * A reason code as a sentence. Example: "M_NEW_BENEFICIARY" -> "The customer has not paid this
 * receiving account before"; an unknown code "M_SOMETHING" -> "Something".
 *
 * 理由コードを、文にする。
 */
export function reason(code) {
  return reasons[code] || words(String(code).replace(/^[A-Z]_/, "").toLowerCase());
}

/**
 * The reasons of a record as a list of short sentences; the code is kept as a tooltip.
 *
 * 記録の理由を、短い文の並びで。コードは、ツールチップに残す。
 */
export function reasonList(codes) {
  return h("ul", { class: "reasons" }, (codes || []).map((code) => h("li", { title: code }, reason(code))));
}

/**
 * A reference as its kind and ID, as a link when the console has a screen for it.
 * Example: "dispute:CB-73976" -> a link "Dispute CB-73976"; "policy:POL-004" -> the text "Policy POL-004".
 *
 * 参照を、種類と ID で。コンソールに画面があるものは、リンクにする。
 */
export function referenceLink(reference) {
  const { text, href } = describeReference(reference);
  return href ? h("a", { href }, text) : h("span", null, text);
}
