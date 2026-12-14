/**
 * The state of a list in the address: sorting, filters and pages as links.
 *
 * アドレスの中の、一覧の状態: 並べ替え、絞り込み、ページを、リンクで表す。
 */
import assert from "node:assert/strict";
import { test } from "node:test";

import { address, apiQuery, pageOf, parseAddress, rangeText, sortChange } from "../../src/riskcopilot/console/static/js/listing.js";

test("an address is split into the screen, the record and the list state / アドレスを、画面・記録・一覧の状態に分ける", () => {
  const detail = parseAddress("#cases/18321");
  assert.deepEqual([detail.id, detail.rest, [...detail.params]], ["cases", ["18321"], []]);
  const listed = parseAddress("#cases?sort=amount&in_ring=1");
  assert.deepEqual([listed.id, listed.rest], ["cases", []]);
  assert.equal(listed.params.get("sort"), "amount");
  assert.equal(parseAddress("").id, "");
  assert.deepEqual(parseAddress("#chat/case:18321").rest, ["case:18321"]);
});

test("changing the list state gives a new address and goes back to the first page / 一覧の状態を変えると、新しいアドレスになり、最初のページに戻る", () => {
  const params = new URLSearchParams("sort=score&page=3");
  assert.equal(address("cases", params, { in_ring: 1 }), "#cases?sort=score&in_ring=1");
  assert.equal(address("cases", params, { page: 4 }), "#cases?sort=score&page=4");
  assert.equal(address("cases", new URLSearchParams("in_ring=1"), { in_ring: null }), "#cases");
  assert.equal(params.get("page"), "3");
});

test("choosing a sorted column again turns its direction round / 並んでいる列をもう一度選ぶと、向きが逆になる", () => {
  assert.deepEqual(sortChange({ sort: "score", order: "desc" }, "score"), { sort: "score", order: "asc" });
  assert.deepEqual(sortChange({ sort: "score", order: "asc" }, "score"), { sort: "score", order: "desc" });
  assert.deepEqual(sortChange({ sort: "score", order: "desc" }, "amount"), { sort: "amount", order: "desc" });
  assert.deepEqual(sortChange({ sort: "urgency", order: "asc" }, "due", "asc"), { sort: "due", order: "asc" });
});

test("only the names a list knows reach the API, and the page becomes an offset / 一覧が知っている名前だけが API に届き、ページは開始位置になる", () => {
  const params = new URLSearchParams("sort=amount&in_ring=1&page=2&drop=table");
  assert.equal(apiQuery(params, ["in_ring", "sort"]), "in_ring=true&sort=amount&limit=50&offset=50");
  assert.equal(apiQuery(params, ["in_ring"], 0), "in_ring=true");
  assert.equal(pageOf(new URLSearchParams("page=-4")), 1);
  assert.equal(pageOf(new URLSearchParams("page=abc")), 1);
});

test("a page says which rows it shows / ページは、何件目から何件目までを出しているかを言う", () => {
  assert.equal(rangeText(2, 50, 3043), "51–100 of 3,043");
  assert.equal(rangeText(61, 50, 3043), "3,001–3,043 of 3,043");
  assert.equal(rangeText(1, 50, 0), "0");
});
