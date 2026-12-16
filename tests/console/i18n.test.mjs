/**
 * The language of the console: its own words in Japanese, everything else untouched.
 *
 * コンソールの言語: コンソール自身の言葉は日本語に、それ以外はそのまま。
 */
import assert from "node:assert/strict";
import { test } from "node:test";

import { currentLanguage, LANGUAGES, setLanguage, t } from "../../src/riskcopilot/console/static/js/i18n.js";

test("in English every text comes back as written / 英語のときは、どの文字も書いたまま返る", () => {
  setLanguage("en");
  for (const text of ["Log out", "Missing: Delivery proof.", "CB-77812", ""]) assert.equal(t(text), text);
});

test("an unknown language means English / 知らない言語は、英語として扱う", () => {
  assert.equal(setLanguage("fr"), "en");
  assert.equal(setLanguage("__proto__"), "en");
  assert.equal(currentLanguage(), "en");
  assert.deepEqual(Object.keys(LANGUAGES), ["en", "ja"]);
});

test("the console's own words are Japanese, with the spaces around them kept / コンソールの言葉は日本語に。前後の空白は残す", () => {
  setLanguage("ja");
  assert.equal(t("Log out"), "ログアウト");
  assert.equal(t(" · unassigned"), " · 担当者なし");
  assert.equal(t("Approver l1"), "承認者 L1");
  assert.equal(t("The amount is high"), "金額が大きい");
});

test("a text with a changing part keeps the part, and translates it when it is a word of the console / 変わる部分は残し、コンソールの言葉なら訳す", () => {
  setLanguage("ja");
  assert.equal(t("4,300 unassigned"), "担当者なし 4,300");
  assert.equal(t("Missing: Order confirmation, Customer history."), "不足: 注文確認、顧客の履歴");
  assert.equal(t("Remove Support agent from u-support-1"), "u-support-1 から サポート担当 を外す");
  assert.equal(t("Remove Support agent from u-support-1?"), "u-support-1 から サポート担当 を外しますか？");
  assert.equal(t("What the customer wrote (2)"), "顧客が書いたもの（2）");
  assert.equal(t("1–50 of 4,300"), "4,300 件中 1–50");
  assert.equal(t("Order confirmation, Delivery proof"), "注文確認、配送の証明");
  assert.equal(t("5 × shared device, 1 × device family"), "共有端末 × 5、端末の系統 × 1");
  assert.equal(t("C20 · Goods not received"), "C20 · 商品が届かない");
});

test("IDs, tokens, amounts and what people wrote are never changed / ID・token・金額・人が書いた文は、変えない", () => {
  setLanguage("ja");
  const stored = [
    "CB-77812",
    "T-0000415",
    "PAN_abcdefghijklmnop",
    "u-analyst-1",
    "12,461.00 INR",
    "Gara PLC",
    "Dear Support team, this is about my transfer of Rs. 12,461.00 to the account.",
    "顧客から電話です。",
    "x".repeat(500),
    "Gara PLC, Refund",
    "T-0000415, 2026-11-01 10:40 UTC, 12,461.00 INR",
  ];
  for (const text of stored) assert.equal(t(text), text);
  assert.equal(t(42), 42);
  assert.equal(t(null), null);
});
