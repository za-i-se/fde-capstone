/**
 * Keeping the numbers on screen current: every few seconds the console asks the server again,
 * for counts only, while the page is visible.
 *
 * Two places can ask: the frame (the numbers next to the menu) and the screen that is on. A
 * screen that is left is forgotten, so nothing keeps asking for a page nobody looks at. Lists
 * are never redrawn from here: a list that moves while a person reads it is worse than a list
 * that says "3 new".
 *
 * 画面の数字を新しく保つ: 数秒ごとに、コンソールがサーバーにもう一度尋ねる。尋ねるのは件数だけで、
 * ページが見えているあいだだけ。
 *
 * 尋ねられる場所は2つ: 枠（メニューの横の数字）と、いま出している画面。離れた画面は忘れるので、
 * 誰も見ていないページのために尋ね続けることはない。一覧は、ここからは描き直さない:
 * 読んでいる最中に動く一覧より、「3 new」と知らせる一覧のほうがよい。
 */

export const PERIOD_MS = 5000;
let frame = null;
let screen = null;
let timer = null;
let asking = false;

/**
 * What the frame asks at each turn (the numbers next to the menu). / 枠が、毎回尋ねること（メニューの横の数字）。
 */
export function onFrame(handler) {
  frame = handler;
}

/**
 * What the screen that is on asks at each turn. A new screen replaces the one before.
 *
 * いま出している画面が、毎回尋ねること。新しい画面は、前の画面のものと入れ替わる。
 */
export function onScreen(handler) {
  screen = handler;
}

/**
 * Forget the screen's question (the person went to another screen). / 画面の問いを忘れる（ほかの画面に移った）。
 */
export function offScreen() {
  screen = null;
}

/**
 * One turn: ask for the frame and for the screen, unless the page is hidden or the turn before
 * is still waiting for its answer. A question that fails is left for the next turn.
 * In: whether the page is visible. Out: how many questions were asked.
 *
 * 1回分: 枠と画面のために尋ねる。ただし、ページが隠れているとき、前の回の答えをまだ待っているときは、
 * 何もしない。失敗した問いは、次の回に任せる。入力: ページが見えているか。出力: 尋ねた問いの数。
 */
export async function turn(visible) {
  if (!visible || asking) return 0;
  asking = true;
  let asked = 0;
  try {
    for (const handler of [frame, screen]) {
      if (!handler) continue;
      asked += 1;
      try {
        await handler();
      } catch {
        // The next turn asks again. / 次の回に、もう一度尋ねる。
      }
    }
  } finally {
    asking = false;
  }
  return asked;
}

/**
 * Start asking every `PERIOD_MS`. Starting twice keeps one clock. / `PERIOD_MS` ごとに尋ね始める。2回始めても、時計は1つ。
 */
export function start() {
  if (timer === null) timer = setInterval(() => turn(document.visibilityState === "visible"), PERIOD_MS);
}

/**
 * Stop asking and forget every question (the person logged out). / 尋ねるのをやめ、問いをすべて忘れる（ログアウトした）。
 */
export function stop() {
  if (timer !== null) clearInterval(timer);
  timer = null;
  frame = null;
  screen = null;
}
