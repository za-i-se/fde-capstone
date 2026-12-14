/**
 * The start of the console: login, the frame with the navigation, and which screen is on.
 *
 * Which screens a person gets follows from `/api/me` (the permissions of their roles at this
 * moment). That only decides what is offered: every screen reads through the API, and the API
 * checks the person again at every call.
 *
 * コンソールの入口: ログイン、ナビゲーションつきの枠、どの画面を出しているか。
 *
 * どの画面を出すかは、`/api/me`（その時点の役割が許していること）から決める。これは、何を並べるかを決めるだけ:
 * どの画面も API を通して読み、API は、呼び出しのたびに、その人をもう一度確かめる。
 */

import { get, onSignedOut, post } from "./api.js";
import * as actions from "./actions.js";
import * as audit from "./audit.js";
import * as cases from "./cases.js";
import * as chat from "./chat.js";
import * as disputes from "./disputes.js";
import { busy, fill, h, message } from "./dom.js";
import * as rings from "./rings.js";
import { hideAll } from "./unmask.js";

// A screen is offered when the person holds one of the permissions in `needs`.
// 画面は、本人が `needs` の権限のどれかを持っているときに出す。
const SCREENS = [
  { id: "cases", title: "Case queue", needs: ["read_cases"], render: cases.render },
  { id: "rings", title: "Fraud rings", needs: ["read_cases"], render: rings.render },
  { id: "disputes", title: "Dispute workbench", needs: ["read_disputes", "read_own_merchant"], render: disputes.render },
  { id: "actions", title: "Approvals", needs: ["read_actions"], render: actions.render },
  { id: "chat", title: "Copilot", needs: ["use_copilot"], render: chat.render },
  { id: "audit", title: "Audit log", needs: ["read_audit_log"], render: audit.render },
];

const root = document.getElementById("app");
let me = null;
let drawing = 0;

/**
 * The screens this person is offered. Example: a merchant user -> only the dispute workbench.
 *
 * この人に出す画面。
 */
function offered() {
  return SCREENS.filter((screen) => screen.needs.some((permission) => me.permissions.includes(permission)));
}

/**
 * The login form. `note` is shown above it (for example after the session ended).
 *
 * ログインのフォーム。`note` は、その上に出す（たとえば、セッションが終わったあと）。
 */
function showLogin(note = "") {
  me = null;
  hideAll();
  chat.forget();
  const user = h("input", { type: "text", required: true, maxlength: 64, autocomplete: "username", autocapitalize: "none", spellcheck: "false" });
  const password = h("input", { type: "password", required: true, maxlength: 256, autocomplete: "current-password" });
  const enter = h("button", { type: "submit", class: "primary" }, "Log in");
  const status = h("div");
  fill(
    root,
    h(
      "main",
      { class: "login" },
      h("h1", null, "Risk Operations Console"),
      h("p", { class: "hint" }, "Payment fraud and dispute operations. Prototype with synthetic data."),
      note ? message("hint", note) : null,
      h(
        "form",
        {
          onsubmit: async (event) => {
            event.preventDefault();
            const body = { user_id: user.value.trim(), password: password.value };
            password.value = "";
            const done = await busy(enter, status, () => post("/api/login", body));
            if (done) start();
          },
        },
        h("label", null, "User ID", user),
        h("label", null, "Password", password),
        enter,
        status,
      ),
    ),
  );
  user.focus();
}

/**
 * Draw the screen named by the address (#cases/18321 -> the cases screen with ["18321"]).
 * Clear values that are on screen are removed first. An answer that arrives after the person
 * moved on is ignored.
 *
 * アドレスが指す画面を描く（#cases/18321 → ケースの画面に ["18321"]）。
 * 画面に出ている平文の値は、先に取り除く。本人がほかの画面に移ったあとで届いた答えは、無視する。
 */
async function route() {
  if (!me) return;
  hideAll();
  const screens = offered();
  const [id, ...rest] = decodeURIComponent(location.hash.replace(/^#/, "")).split("/");
  const screen = screens.find((candidate) => candidate.id === id) || screens[0];
  const main = document.getElementById("screen");
  for (const link of document.querySelectorAll("nav a")) {
    if (screen && link.getAttribute("href") === `#${screen.id}`) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  if (!screen) {
    fill(main, message("hint", "No screen of this console belongs to your role."));
    return;
  }
  const turn = ++drawing;
  const holder = h("div");
  fill(main, message("hint", "Loading…"));
  try {
    await screen.render(holder, me, rest);
    if (turn === drawing) fill(main, holder);
  } catch (error) {
    if (turn === drawing && me) fill(main, message("error", error.message));
  }
}

/**
 * End the session on the server and go back to the login form.
 *
 * サーバーのセッションを終わらせ、ログインのフォームに戻る。
 */
async function logout(button, status) {
  const done = await busy(button, status, () => post("/api/logout"));
  if (done === undefined) return;
  location.hash = "";
  showLogin("You are logged out.");
}

/**
 * Ask the server who is logged in and draw the frame, or the login form when nobody is.
 *
 * 誰がログインしているかをサーバーに尋ね、枠を描く。誰もログインしていなければ、ログインのフォームを出す。
 */
async function start() {
  try {
    me = await get("/api/me");
  } catch (error) {
    // A 401 already led to the login form (see `onSignedOut`); anything else is shown there.
    // 401 なら、すでにログインのフォームに移っている（`onSignedOut` を参照）。それ以外は、そこに出す。
    if (error.status !== 401) showLogin(error.message);
    return;
  }
  const status = h("span", { class: "inline-status" });
  const leave = h("button", { type: "button", class: "small", onclick: () => logout(leave, status) }, "Log out");
  fill(
    root,
    h(
      "header",
      { class: "top" },
      h("strong", null, "Risk Operations Console"),
      h("nav", { "aria-label": "Screens" }, offered().map((screen) => h("a", { href: `#${screen.id}` }, screen.title))),
      h("span", { class: "who" }, `${me.display_name} (${me.roles.join(", ")})${me.merchant_id ? ` — ${me.merchant_id}` : ""}`, status, leave),
    ),
    h("main", { id: "screen" }),
  );
  route();
}

onSignedOut(() => {
  if (me) showLogin("Your session has ended. Log in again.");
  else showLogin();
});
window.addEventListener("hashchange", route);
start();
