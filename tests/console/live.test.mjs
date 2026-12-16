/**
 * Keeping the numbers current: who is asked at a turn, and when nobody is.
 *
 * 数字を新しく保つ: 1回分で誰が尋ねられるか、そして、誰も尋ねられないのはいつか。
 */
import assert from "node:assert/strict";
import { test } from "node:test";

import { offScreen, onFrame, onScreen, stop, turn } from "../../src/riskcopilot/console/static/js/live.js";

test("a visible page asks for the frame and for the screen that is on / 見えているページは、枠と、出している画面のために尋ねる", async () => {
  const asked = [];
  onFrame(() => asked.push("frame"));
  onScreen(() => asked.push("first screen"));
  onScreen(() => asked.push("second screen"));

  assert.equal(await turn(true), 2);
  assert.deepEqual(asked, ["frame", "second screen"]);
  stop();
});

test("a hidden page asks nothing, and a screen that was left is forgotten / 隠れたページは何も尋ねず、離れた画面は忘れる", async () => {
  const asked = [];
  onFrame(() => asked.push("frame"));
  onScreen(() => asked.push("screen"));

  assert.equal(await turn(false), 0);
  offScreen();
  assert.equal(await turn(true), 1);
  assert.deepEqual(asked, ["frame"]);
  stop();
  assert.equal(await turn(true), 0);
});

test("a question that fails does not stop the other, and a slow turn is not doubled / 失敗した問いは、もう一方を止めない。遅い回は、重ねない", async () => {
  const asked = [];
  let release;
  onFrame(() => {
    throw new Error("the server did not answer");
  });
  onScreen(() => new Promise((done) => {
    asked.push("screen");
    release = done;
  }));

  const slow = turn(true);
  await Promise.resolve();
  await Promise.resolve();
  assert.equal(await turn(true), 0);
  release();
  assert.equal(await slow, 2);
  assert.deepEqual(asked, ["screen"]);
  stop();
});
