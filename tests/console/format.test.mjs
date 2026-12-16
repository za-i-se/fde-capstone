/**
 * Dates, amounts, labels and the five-minute limit of a clear value, as the console writes them.
 *
 * コンソールが書く、日時・金額・ラベルと、平文の値の 5 分の上限。
 */
import assert from "node:assert/strict";
import { test } from "node:test";

import { card, count, describeReference, eventText, hoursLeft, money, percent, plain, remainingMs, score, shortWhen, when, words } from "../../src/riskcopilot/console/static/js/format.js";

test("a moment is written in UTC, and an empty one as nothing / 時点は UTC で書き、空なら何も書かない", () => {
  assert.equal(when("2026-12-01T23:37:38Z"), "2026-12-01 23:37 UTC");
  assert.equal(when("2026-12-05T06:00:00+05:30"), "2026-12-05 00:30 UTC");
  assert.equal(when(null), "");
  assert.equal(when("not a date"), "not a date");
  assert.equal(shortWhen("2026-12-01T23:37:38Z"), "1 Dec, 23:37");
  assert.equal(shortWhen("2026-11-22T18:54:00+05:30"), "22 Nov, 13:24");
  assert.equal(shortWhen(null), "");
});

test("an amount keeps every digit, however large / 金額は、どれだけ大きくても、桁を落とさない", () => {
  assert.equal(money("17900.01", "INR"), "17,900.01 INR");
  assert.equal(money("11183095.64"), "11,183,095.64");
  assert.equal(money("90071992547409935.5", "INR"), "90,071,992,547,409,935.50 INR");
  assert.equal(money(4000, "INR"), "4,000.00 INR");
  assert.equal(money(null, "INR"), "");
});

test("code names become words / コード上の名前は、言葉になる", () => {
  assert.equal(words("goods_not_received"), "Goods not received");
  assert.equal(words(null), "");
  assert.equal(score(0.273607), "0.274");
  assert.equal(hoursLeft(30.5), "in 30.5 h");
  assert.equal(hoursLeft(-71.8), "71.8 h overdue");
});

test("any value of an answer becomes one line of text / 答えのどんな値も、1行の文字になる", () => {
  assert.equal(plain(["a", "b"]), "a, b");
  assert.equal(plain({ devices: 12, shared_device: 5 }), "devices: 12; shared device: 5");
  assert.equal(plain(null), "");
  assert.equal(plain({ merchant_id: "M-20431" }), "merchant id: M-20431");
});

test("a clear value stays at most five minutes, whatever the server says / 平文の値は、サーバーが何と言っても、最長 5 分", () => {
  const now = Date.parse("2026-12-14T10:00:00Z");
  assert.equal(remainingMs("2026-12-14T10:02:00Z", now), 120000);
  assert.equal(remainingMs("2026-12-14T11:00:00Z", now), 300000);
  assert.equal(remainingMs("2026-12-14T09:59:00Z", now), 0);
  assert.equal(remainingMs("nonsense", now), 300000);
});

test("a reference is shown as its kind and ID, with its screen when there is one / 参照は、種類と ID で見せる。画面があれば、そのアドレスも", () => {
  assert.deepEqual(describeReference("dispute:CB-73976"), { text: "Dispute CB-73976", href: "#disputes/CB-73976" });
  assert.deepEqual(describeReference("policy:POL-004"), { text: "Policy POL-004", href: null });
  assert.deepEqual(describeReference("case:18321"), { text: "Case 18321", href: "#cases/18321" });
  assert.deepEqual(describeReference("something else"), { text: "something else", href: null });
});

test("a history line and counts read as words / 履歴の行と件数は、言葉として読める", () => {
  assert.equal(eventText("block_card on PAN_7jyom2rgzyl6wpyi: verified"), "Block card on PAN_7jyom2rgzyl6wpyi — verified");
  assert.equal(eventText("The role required for this is missing."), "The role required for this is missing.");
  assert.equal(count(5800), "5,800");
  assert.equal(count(null), "");
  assert.deepEqual([percent(0.7234), percent(1.2), percent(-1), percent("x")], [72, 100, 0, 0]);
});

test("a card is shown by its last four digits only / カードは、下4桁だけで見せる", () => {
  assert.equal(card("3730"), "…3730");
  assert.equal(card(null), null);
  assert.equal(card(""), null);
});
