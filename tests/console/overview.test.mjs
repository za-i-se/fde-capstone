/**
 * The Overview's panel "Were the alerts right?": its numbers are alerts (one for each transaction),
 * with the cases they came from beside them, in English and in Japanese.
 *
 * Overview の「Alert は正しかったか」のパネル: 数字は alert（取引1件につき1件）で、もとになったケースの件数を
 * 横に添える。英語と日本語で。
 */
import assert from "node:assert/strict";
import { test } from "node:test";

import { setLanguage, t } from "../../src/riskcopilot/console/static/js/i18n.js";
import { inCases, ofAlerts } from "../../src/riskcopilot/console/static/js/overview.js";

test("a bar of alerts says how many cases they came from / alert の棒は、いくつのケースのものかを言う", () => {
  assert.equal(inCases(978), "in 978 cases");
  assert.equal(inCases(1), "in 1 case");
  assert.equal(inCases(1480), "in 1,480 cases");
});

test("a share is shown with the alerts behind it, and as a dash when nothing is judged / 割合は alert の件数と一緒に。判定がなければ「–」", () => {
  assert.equal(ofAlerts(0.8551, 3706), "85.5% (3,706 alerts)");
  assert.equal(ofAlerts(1, 1), "100.0% (1 alert)");
  assert.equal(ofAlerts(null, 0), "–");
});

test("the panel's words are Japanese and keep the numbers / パネルの言葉は日本語になり、数字は残る", () => {
  setLanguage("ja");
  try {
    assert.equal(t(inCases(978)), "Case 978 件");
    assert.equal(t(inCases(1)), "Case 1 件");
    assert.equal(t(ofAlerts(0.1449, 628)), "14.5%（628 件）");
    assert.equal(t("Alerts closed as fraud"), "不正として完了した Alert");
    assert.equal(t("Judged alerts (transactions)"), "判定済みの Alert（取引）");
    assert.match(t("Counted in alerts, and an alert is raised for one transaction. The outcome, fraud or false alarm, is given to a case, so every alert of a case counts with the outcome of its case. Alert precision is the share of judged alerts that were fraud; the false positive rate is the rest, the share that were false alarms."), /取引1件につき1件/);
  } finally {
    setLanguage("en");
  }
});
