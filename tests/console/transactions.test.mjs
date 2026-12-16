/**
 * The transactions screen: what a band means, with the threshold that decides it.
 *
 * 取引の画面: band の意味を、決め手のしきい値と一緒に。
 */
import assert from "node:assert/strict";
import { test } from "node:test";

import { setLanguage, t } from "../../src/riskcopilot/console/static/js/i18n.js";
import { bandMeaning, cut, shownReasons } from "../../src/riskcopilot/console/static/js/transactions.js";

const LIMITS = { review_threshold: 0.15, high_threshold: 0.9 };

test("each band is explained by its threshold / band ごとに、しきい値で説明する", () => {
  assert.equal(bandMeaning("none", LIMITS), "Below 0.15: no alert was raised.");
  assert.equal(bandMeaning("review", LIMITS), "From 0.15 to below 0.9: an alert for review.");
  assert.equal(bandMeaning("high", LIMITS), "At or above 0.9: an alert in the high band.");
});

test("a score is cut, not rounded, so that it never reads as a threshold it did not reach / スコアは切り捨てる。届いていないしきい値に見えないように", () => {
  assert.equal(cut(0.149996), "0.149");
  assert.equal(cut(0.150002), "0.150");
  assert.equal(cut(0.899956), "0.899");
  assert.equal(cut(0.57), "0.570");
  assert.equal(cut(1), "1.000");
  assert.equal(cut("0.072203"), "0.072");
});

test("the explanations have their Japanese / 説明には、日本語がある", () => {
  setLanguage("ja");
  assert.equal(t(bandMeaning("none", LIMITS)), "0.15 未満: Alert は出ていません。");
  assert.equal(t(bandMeaning("review", LIMITS)), "0.15 以上 0.9 未満: Review の Alert。");
  assert.equal(t(bandMeaning("high", LIMITS)), "0.9 以上: High の Alert。");
  assert.equal(t("1.000 · High"), "1.000 · High");
  setLanguage("en");
});

test("a transaction that raised no alert shows no reasons / Alert にならなかった取引は、理由を見せない", () => {
  assert.deepEqual(shownReasons("none", ["M_TRANSACTION_TYPE"]), []);
  assert.deepEqual(shownReasons("review", ["M_TRANSACTION_TYPE"]), ["M_TRANSACTION_TYPE"]);
  assert.deepEqual(shownReasons("high", ["R_CARD_TESTING", "M_HIGH_AMOUNT"]), ["R_CARD_TESTING", "M_HIGH_AMOUNT"]);
  assert.deepEqual(shownReasons("high", null), []);
});
