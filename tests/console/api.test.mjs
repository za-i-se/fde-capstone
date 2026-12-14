/**
 * The one script that calls the server: what it sends, and how it reports an answer that is not a success.
 *
 * サーバーを呼ぶ、ただ1つのスクリプト: 何を送るか、成功ではない答えをどう伝えるか。
 */
import assert from "node:assert/strict";
import { afterEach, test } from "node:test";

import { ApiError, call, describe, newKey, onSignedOut, post } from "../../src/riskcopilot/console/static/js/api.js";
import { actionName } from "../../src/riskcopilot/console/static/js/actions.js";
import { sourceName } from "../../src/riskcopilot/console/static/js/chat.js";

const realFetch = globalThis.fetch;
let sent = [];

/**
 * Replace `fetch` by one that records the request and answers with this status and body.
 *
 * `fetch` を、リクエストを記録し、この状態と本文で答えるものに置き換える。
 */
function serverAnswers(status, body) {
  sent = [];
  globalThis.fetch = async (path, options) => {
    sent.push({ path, options });
    return { ok: status >= 200 && status < 300, status, json: async () => body };
  };
}

afterEach(() => {
  globalThis.fetch = realFetch;
  onSignedOut(() => {});
});

test("every request carries the console header and this site's cookie only / どのリクエストにも、コンソールのヘッダーと、このサイトの Cookie だけが付く", async () => {
  serverAnswers(200, { ok: true });
  assert.deepEqual(await post("/api/cases/1/assign"), { ok: true });
  const { path, options } = sent[0];
  assert.equal(path, "/api/cases/1/assign");
  assert.equal(options.method, "POST");
  assert.equal(options.headers["X-Requested-With"], "riskcopilot-console");
  assert.equal(options.credentials, "same-origin");
  assert.equal(options.cache, "no-store");
  assert.equal(options.body, "{}");
});

test("a refusal becomes an error with the server's sentence / 断りは、サーバーの文が入ったエラーになる", async () => {
  serverAnswers(403, { error: "The role required for this is missing." });
  await assert.rejects(call("GET", "/api/audit"), (error) => {
    assert.ok(error instanceof ApiError);
    assert.equal(error.status, 403);
    assert.equal(error.message, "The role required for this is missing.");
    return true;
  });
});

test("the fields of an invalid request and the reference of a failure are shown / 正しくないリクエストの項目名と、障害の参照番号を見せる", () => {
  assert.equal(describe(422, { error: "The request is not valid.", fields: ["reason", "target"] }), "The request is not valid. Check: reason, target.");
  assert.equal(describe(500, { error: "Something went wrong.", reference: "ab12cd34" }), "Something went wrong. Reference: ab12cd34.");
  assert.equal(describe(502, {}), "The request failed (502).");
});

test("an ended session is reported once, but a wrong password is not an ended session / 終わったセッションは知らせる。ただし、誤ったパスワードは、セッションの終わりではない", async () => {
  let ended = 0;
  onSignedOut(() => { ended += 1; });
  serverAnswers(401, { error: "Log in first." });
  await assert.rejects(call("GET", "/api/cases"));
  assert.equal(ended, 1);
  await assert.rejects(post("/api/login", { user_id: "u", password: "p" }));
  assert.equal(ended, 1);
});

test("a server that does not answer gives a sentence, not a crash / 答えないサーバーには、文で応える（落ちない）", async () => {
  globalThis.fetch = async () => { throw new TypeError("network"); };
  await assert.rejects(call("GET", "/api/me"), (error) => error.status === 0 && /did not answer/.test(error.message));
});

test("an idempotency key fits what the server accepts, and two keys differ / 冪等性キーは、サーバーが受け付ける形で、2つは異なる", () => {
  const key = newKey();
  assert.match(key, /^[A-Za-z0-9_-]{8,80}$/);
  assert.notEqual(key, newKey());
});

test("codes on screen are named for people / 画面に出るコードには、人に分かる名前を付ける", () => {
  const tools = [{ source: "T1", tool: "merchant_profile" }, { source: "T2", tool: "some_new_tool" }];
  assert.equal(sourceName("T1", tools), "Merchant profile");
  assert.equal(sourceName("T2", tools), "Some new tool");
  assert.equal(sourceName("Q", tools), "Your question");
  assert.equal(sourceName("T9", tools), "T9");
  assert.equal(actionName({ action_type: "payout_hold", reverses: null }), "Payout hold");
  assert.equal(actionName({ action_type: "payout_hold", reverses: "abc" }), "Reversal of payout hold");
});
