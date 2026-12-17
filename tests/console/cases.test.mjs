/**
 * Closing a case as fraud with payments set apart as not fraud: the words on the button, what the
 * page says afterwards and how each alert of a closed case is marked, in English and in Japanese.
 *
 * 不正ではない支払いを分けて、ケースを不正として閉じる: ボタンの文字、閉じたあとにページが言うこと、
 * 閉じたケースの alert に付く印。英語と日本語で。
 */
import assert from "node:assert/strict";
import { test } from "node:test";

import { closeAsFraudLabel, closedText, judged } from "../../src/riskcopilot/console/static/js/cases.js";
import { setLanguage, t } from "../../src/riskcopilot/console/static/js/i18n.js";

test("the button says how many alerts are closed as fraud and how many are not / ボタンは、不正として閉じる件数と、そうでない件数を言う", () => {
  assert.equal(closeAsFraudLabel(5, 0), "Yes, close as fraud");
  assert.equal(closeAsFraudLabel(5, 2), "Yes, close: 3 fraud, 2 not fraud");
  assert.equal(closedText("false_alarm"), "The case is closed as a false alarm.");
  assert.equal(closedText("fraud"), "The case is closed as fraud.");
  assert.equal(closedText("fraud", 2), "The case is closed as fraud; 2 of its payments as not fraud.");
});

test("an alert of a closed case is marked by its own outcome, else by its case's / 閉じたケースの alert の印は、alert 自身の outcome から。なければ、ケースの outcome から", () => {
  assert.deepEqual(judged({ outcome: "false_alarm" }, { outcome: "fraud" }), ["badge ok", "Not fraud"]);
  assert.deepEqual(judged({ outcome: "fraud" }, { outcome: "fraud" }), ["badge bad", "Fraud"]);
  assert.deepEqual(judged({ outcome: null }, { outcome: "fraud" }), ["badge bad", "Fraud"]);
  assert.deepEqual(judged({ outcome: null }, { outcome: "false_alarm" }), ["badge ok", "Not fraud"]);
  assert.equal(judged({ outcome: null }, { outcome: null }), null);
});

test("the words of closing are Japanese and keep the numbers / 閉じるときの言葉は日本語になり、数字は残る", () => {
  setLanguage("ja");
  try {
    assert.equal(t(closeAsFraudLabel(5, 0)), "はい、不正として完了します");
    assert.equal(t(closeAsFraudLabel(5, 2)), "はい、完了します（不正 3 件、不正ではない 2 件）");
    assert.equal(t(closedText("fraud", 2)), "Case を不正として完了しました。2 件の支払いは、不正ではないとしました。");
    assert.equal(t(closedText("fraud")), "Case を完了しました。");
    assert.equal(t("Not fraud"), "不正ではない");
    assert.equal(t("Which payments were fraud?"), "どの支払いが不正でしたか");
  } finally {
    setLanguage("en");
  }
});
