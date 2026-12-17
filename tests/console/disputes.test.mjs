/**
 * The dispute screen's follow-up: the marks of a row and the sentence of a recorded step,
 * in English and in Japanese (ADR 0044).
 *
 * dispute の画面のフォローアップ: 行に付ける印と、記録されたステップの文。英語と日本語で（ADR 0044）。
 */
import assert from "node:assert/strict";
import { test } from "node:test";

import { askedOfMerchant, followUpMarks, fraudSideMark, stepText } from "../../src/riskcopilot/console/static/js/disputes.js";
import { setLanguage, t } from "../../src/riskcopilot/console/static/js/i18n.js";

const AT = "2026-12-01T09:00:00+00:00";

test("a row is marked with what was done about it, and with nothing when nothing was / 行には、行われたことを印として付ける。何もなければ、付けない", () => {
  assert.deepEqual(followUpMarks({ asked_at: null, decision: null, overdue_recorded: false }), []);
  assert.deepEqual(followUpMarks({ asked_at: AT, decision: null, overdue_recorded: false }), [["badge", "Merchant asked"]]);
  assert.deepEqual(
    followUpMarks({ asked_at: AT, decision: "accept", overdue_recorded: true }).map(([, text]) => text),
    ["Loss recorded", "Accepted", "Merchant asked"],
  );
  assert.deepEqual(followUpMarks({ asked_at: null, decision: "contest", overdue_recorded: false }), [["badge ok", "Contest"]]);
});

test("a recorded step reads as one sentence with who and when / 記録されたステップは、誰が・いつを含む1文になる", () => {
  const asked = { kind: "evidence_requested", by: "u-analyst-1", at: AT, detail: { kinds: ["order_confirmation", "delivery_proof"] }, note: "" };
  const accepted = { kind: "decided", by: "u-approver1-1", at: AT, detail: { decision: "accept" }, note: "No proof." };
  const contested = { kind: "decided", by: "u-approver2-1", at: AT, detail: { decision: "contest" }, note: "It arrived." };
  const missed = { kind: "overdue_recorded", by: "u-approver1-1", at: AT, detail: { reason: "merchant_did_not_answer", loss: 10600.5, currency: "INR" }, note: "" };

  assert.equal(stepText(asked), "Asked the merchant for: Order confirmation, Delivery proof (u-analyst-1, 2026-12-01 09:00 UTC)");
  assert.equal(stepText(accepted), "The team lead decided to accept the chargeback (u-approver1-1, 2026-12-01 09:00 UTC)");
  assert.equal(stepText(contested), "The team lead decided to contest (u-approver2-1, 2026-12-01 09:00 UTC)");
  assert.equal(stepText(missed), "Missed deadline recorded: Merchant did not answer. Loss: 10,600.50 INR (u-approver1-1, 2026-12-01 09:00 UTC)");
});

test("the sentences and the marks have their Japanese, and IDs, times and amounts stay as they are / 文と印には日本語があり、ID・時刻・金額は、そのまま残る", () => {
  const missed = { kind: "overdue_recorded", by: "u-approver1-1", at: AT, detail: { reason: "merchant_did_not_answer", loss: 10600.5, currency: "INR" }, note: "" };
  setLanguage("ja");
  try {
    assert.equal(t("Merchant asked"), "加盟店に依頼済み");
    assert.equal(t("The team lead decided to accept the chargeback (u-approver1-1, 2026-12-01 09:00 UTC)"), "チームリーダーが、Chargeback を受け入れると決めました（u-approver1-1、2026-12-01 09:00 UTC）");
    assert.equal(t(stepText(missed)), "過ぎた期限を記録: 加盟店から返答がなかった。損失: 10,600.50 INR（u-approver1-1、2026-12-01 09:00 UTC）");
    assert.equal(t("You were asked for: Order confirmation, Delivery proof (2026-12-01 09:00 UTC)").startsWith("依頼されています: "), true);
  } finally {
    setLanguage("en");
  }
});

test("a merchant's own row is marked only while the dispute is open and evidence was asked for / 加盟店自身の行に印が付くのは、dispute が open で、証拠を依頼されているあいだだけ", () => {
  assert.equal(askedOfMerchant({ status: "open", asked_at: AT }), true);
  assert.equal(askedOfMerchant({ status: "open", asked_at: null }), false);
  assert.equal(askedOfMerchant({ status: "lost", asked_at: AT }), false);
  setLanguage("ja");
  try {
    assert.equal(t("Evidence requested"), "Evidence の依頼あり");
    assert.equal(t("12 disputes of your merchant: open ones first, nearest deadline first."), "あなたの加盟店の Dispute 12 件。Open のものが先で、期限の近い順です。");
  } finally {
    setLanguage("en");
  }
});

test("a row the fraud side sent a finding about is marked, red only when it says not to contest / 不正の側から記録が届いている行に印を付ける。赤は「反論しない」のときだけ", () => {
  assert.equal(fraudSideMark({ fraud_side: null }), null);
  assert.equal(fraudSideMark({}), null);
  assert.equal(fraudSideMark({ fraud_side: "something_else" }), null);
  assert.deepEqual(fraudSideMark({ fraud_side: "do_not_contest" }), ["badge bad", "From the fraud side", "Do not contest: accept the chargeback."]);
  assert.deepEqual(fraudSideMark({ fraud_side: "note" }), ["badge", "From the fraud side", "Consider it before you respond."]);
  setLanguage("ja");
  try {
    assert.equal(t("From the fraud side"), "不正の担当から");
    assert.equal(t("Do not contest: accept the chargeback."), "反論しないでください: chargeback を受け入れます。");
    assert.equal(t("Consider it before you respond."), "回答の前に考慮してください。");
    assert.equal(t("From the fraud side (3)"), "不正の担当から（3）");
  } finally {
    setLanguage("en");
  }
});
