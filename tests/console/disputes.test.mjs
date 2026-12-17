/**
 * The dispute screen's follow-up: the marks of a row and the sentence of a recorded step,
 * in English and in Japanese (ADR 0044).
 *
 * dispute の画面のフォローアップ: 行に付ける印と、記録されたステップの文。英語と日本語で（ADR 0044）。
 */
import assert from "node:assert/strict";
import { test } from "node:test";

import { askedOfMerchant, customerCaseMark, customerCaseText, followUpMarks, stepText } from "../../src/riskcopilot/console/static/js/disputes.js";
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

test("a row says what the customer's fraud case found, red only for fraud, and the sentence says it is the customer's case / 行に、顧客の fraud case の判定を出す。赤は fraud だけ。文は、顧客の case のことだと伝える", () => {
  const fraud = { verdict: "fraud", case_id: 812, closed_by: "u-analyst-1", closed_at: AT, payment_alerted: false };
  const alarm = { verdict: "false_alarm", case_id: 77, closed_by: "u-analyst-2", closed_at: AT, payment_alerted: true };
  const open = { verdict: "open", case_id: 9, closed_by: null, closed_at: null, payment_alerted: true };

  assert.equal(customerCaseMark({ customer_case: null }), null);
  assert.equal(customerCaseMark({}), null);
  assert.equal(customerCaseMark({ customer_case: { verdict: "something_else" } }), null);
  assert.deepEqual(customerCaseMark({ customer_case: fraud }).slice(0, 2), ["badge bad", "Case: fraud"]);
  assert.deepEqual(customerCaseMark({ customer_case: alarm }).slice(0, 2), ["badge", "Case: false alarm"]);
  assert.deepEqual(customerCaseMark({ customer_case: open }).slice(0, 2), ["quiet", "Case: open"]);
  assert.equal(customerCaseMark({ customer_case: fraud })[2], customerCaseText(fraud));
  assert.equal(customerCaseText(fraud), "Case 812 of this customer was closed as fraud (u-analyst-1, 2026-12-01 09:00 UTC). This payment is not one of the alerts of that case.");
  assert.equal(customerCaseText(alarm), "Case 77 of this customer was closed as a false alarm (u-analyst-2, 2026-12-01 09:00 UTC). This payment is one of the alerts of that case.");
  assert.equal(customerCaseText(open), "Case 9 of this customer is open: the investigation is not finished. This payment is one of the alerts of that case.");
  assert.equal(customerCaseText(null), "This customer has no fraud case.");
  setLanguage("ja");
  try {
    assert.equal(t(customerCaseText(fraud)), "この顧客の Case 812 は、fraud として完了しています（u-analyst-1、2026-12-01 09:00 UTC）。この支払いは、その Case の Alert には入っていません。");
    assert.equal(t(customerCaseText(alarm)), "この顧客の Case 77 は、誤検知として完了しています（u-analyst-2、2026-12-01 09:00 UTC）。この支払いは、その Case の Alert の 1 つです。");
    assert.equal(t(customerCaseText(open)), "この顧客の Case 9 は、調査中です。この支払いは、その Case の Alert の 1 つです。");
    assert.equal(t(customerCaseText({ ...open, payment_alerted: false })), "この顧客の Case 9 は、調査中です。この支払いは、その Case の Alert には入っていません。");
    assert.equal(t(customerCaseText({ ...fraud, payment_alerted: true })).endsWith("この支払いは、その Case の Alert の 1 つです。"), true);
    assert.equal(t(customerCaseText({ ...alarm, payment_alerted: false })).endsWith("この支払いは、その Case の Alert には入っていません。"), true);
    assert.equal(t(customerCaseText(null)), "この顧客には fraud case がありません。");
    assert.equal(t("Case: fraud (235)"), "Case: 不正（235）");
    assert.equal(t("Case 812 of this customer was closed as fraud (u-analyst-1, 2026-12-01 09:00 UTC). Do not contest: accept the chargeback."), "この顧客の Case 812 は、fraud として完了しています（u-analyst-1、2026-12-01 09:00 UTC）。反論しないでください: chargeback を受け入れます。");
    assert.equal(t("Case 812 of this customer was closed as fraud (u-analyst-1, 2026-12-01 09:00 UTC). Consider it before you respond."), "この顧客の Case 812 は、fraud として完了しています（u-analyst-1、2026-12-01 09:00 UTC）。回答の前に考慮してください。");
    assert.equal(t("Customer's case"), "顧客の Case");
    assert.equal(t("Case: fraud"), "Case: 不正");
    assert.equal(t("Case: false alarm"), "Case: 誤検知");
    assert.equal(t("Case: open"), "Case: 調査中");
  } finally {
    setLanguage("en");
  }
});
