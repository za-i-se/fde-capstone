/**
 * Dates, amounts and labels as text. These functions touch no page, so they are tested on their own.
 *
 * 日時・金額・ラベルを文字にする。ページに触れない関数なので、単体でテストしている。
 */

/**
 * A moment as text in UTC. Example: "2026-12-01T23:37:38Z" -> "2026-12-01 23:37 UTC"; null -> "".
 *
 * 時点を、UTC の文字にする。
 */
export function when(iso) {
  if (!iso) return "";
  const moment = new Date(iso);
  if (Number.isNaN(moment.getTime())) return String(iso);
  return `${moment.toISOString().slice(0, 16).replace("T", " ")} UTC`;
}

/**
 * An amount with its currency. Example: ("17900.01", "INR") -> "17,900.01 INR"; (null, "INR") -> "".
 * The digits are grouped from the text itself, so a large amount is never rounded by a float.
 *
 * 金額と通貨。桁の区切りは、文字のまま付ける。大きな金額が、浮動小数点で丸められないようにするため。
 */
export function money(amount, currency = "") {
  if (amount === null || amount === undefined || amount === "") return "";
  const [whole, fraction = ""] = String(amount).split(".");
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  const cents = fraction.padEnd(2, "0").slice(0, 2);
  return `${grouped}.${cents}${currency ? ` ${currency}` : ""}`;
}

/**
 * A code name as words. Example: "goods_not_received" -> "Goods not received".
 *
 * コード上の名前を、言葉にする。
 */
export function words(name) {
  const text = String(name ?? "").replaceAll("_", " ").trim();
  return text ? text[0].toUpperCase() + text.slice(1) : "";
}

/**
 * A score between 0 and 1 with three decimals. Example: 0.273607 -> "0.274".
 *
 * 0〜1 のスコアを、小数3桁で。
 */
export function score(value) {
  return value === null || value === undefined ? "" : Number(value).toFixed(3);
}

/**
 * Hours until a deadline as text. Example: 30.5 -> "in 30.5 h"; -71.8 -> "71.8 h overdue".
 *
 * 期限までの時間を、文字にする。
 */
export function hoursLeft(hours) {
  if (hours === null || hours === undefined) return "";
  return hours < 0 ? `${Math.abs(hours).toFixed(1)} h overdue` : `in ${Number(hours).toFixed(1)} h`;
}

/**
 * Any value of an API answer as one line of text, for lists of facts whose names are not known in advance.
 * Example: ["a", "b"] -> "a, b"; {devices: 12} -> "devices: 12"; null -> "".
 *
 * API の答えの値を、1行の文字にする。名前があらかじめ分からない事実の一覧のため。
 */
export function plain(value) {
  if (value === null || value === undefined) return "";
  if (Array.isArray(value)) return value.map(plain).join(", ");
  if (typeof value === "object") {
    return Object.entries(value)
      .map(([name, inner]) => `${words(name).toLowerCase()}: ${plain(inner)}`)
      .join("; ");
  }
  return String(value);
}

/**
 * How many milliseconds a clear value may still stay on screen: until `expiresAt`, never longer
 * than `limitMs` from now, never less than zero.
 * Example: expires in 2 minutes -> 120000; expires in an hour -> 300000; expired -> 0.
 *
 * 平文の値を、あと何ミリ秒、画面に出しておいてよいか: `expiresAt` まで。ただし、今から `limitMs` を超えず、
 * 0 を下回らない。サーバーが返した期限がおかしくても、5 分を超えて出し続けないため。
 */
export function remainingMs(expiresAt, now, limitMs = 5 * 60 * 1000) {
  const until = new Date(expiresAt).getTime() - now;
  if (Number.isNaN(until)) return limitMs;
  return Math.max(0, Math.min(until, limitMs));
}
