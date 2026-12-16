/**
 * The source files screen: what the intake found in a file, as short lines, never a value.
 *
 * ソースのファイルの画面: intake がファイルに見つけたものを短い行にする。値は出さない。
 */
import assert from "node:assert/strict";
import { test } from "node:test";

import { afterOf, findingsOf } from "../../src/riskcopilot/console/static/js/sources.js";

test("a file taken in says what it was, the counts and the kinds of what was protected / 取り込んだファイルは、何だったか・数・保護したものの種類を言う", () => {
  const file = {
    status: "taken_in",
    result: {
      files: [
        {
          name: "payments.csv", outcome: "taken in", why: "", source: "transactions_csv", rows: 3,
          rows_suspected_of_fraud: 1, handed_on: 3, already_known: 0,
          ingestion: { inserted: 3 }, findings: { stopped: {}, protected: { CARD_NUMBER: 3 }, suspected: {} },
        },
      ],
      scoring: { stored: 3, alerts: 1 },
    },
  };
  assert.deepEqual(findingsOf(file), [
    "Transactions csv: 3 read, 3 added, 0 already known, 1 suspected of fraud.",
    "Protected: CARD_NUMBER ×3",
  ]);
});

test("a refused file gives its reason, and a file seen before says so / 断ったファイルは理由を、前に受け取ったファイルはそのことを言う", () => {
  const refused = { result: { files: [{ name: "run.csv", outcome: "refused", why: "A program or a script", findings: {} }] } };
  assert.deepEqual(findingsOf(refused), ["run.csv: A program or a script"]);
  assert.deepEqual(findingsOf({ result: { why: "The same content was taken in as a.csv." } }), ["The same content was taken in as a.csv."]);
  assert.deepEqual(findingsOf({ result: null }), []);
});

test("what followed: scoring for transactions, the search index for documents / その後: 取引は scoring、文書は検索の索引", () => {
  assert.equal(afterOf({ result: { scoring: { stored: 3, alerts: 1 } } }), "3 scored, 1 alert");
  assert.equal(afterOf({ result: { scoring: { published: 3 } } }), "3 sent to the event stream");
  assert.equal(afterOf({ result: { search: { chunks_added: 4, vectors: true } } }), "4 passages searchable");
  assert.equal(afterOf({ result: null }), "—");
});
