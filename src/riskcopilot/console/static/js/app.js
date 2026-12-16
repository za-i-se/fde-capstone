/**
 * The start of the console: login, the frame (menu at the side, the screen, the copilot panel),
 * and which screen is on.
 *
 * Which screens a person gets follows from `/api/me` (the permissions of their roles at this
 * moment). That only decides what is offered: every screen reads through the API, and the API
 * checks the person again at every call.
 *
 * コンソールの入口: ログイン、枠（横のメニュー、画面、コパイロットの欄）、どの画面を出しているか。
 *
 * どの画面を出すかは、`/api/me`（その時点の役割が許していること）から決める。これは、何を並べるかを決めるだけ:
 * どの画面も API を通して読み、API は、呼び出しのたびに、その人をもう一度確かめる。
 */

import { get, onSignedOut, post, watch } from "./api.js";
import * as actions from "./actions.js";
import * as audit from "./audit.js";
import * as cases from "./cases.js";
import * as chat from "./chat.js";
import * as disputes from "./disputes.js";
import { busy, fill, h, icon, message, raw } from "./dom.js";
import { count, words } from "./format.js";
import { currentLanguage, LANGUAGES, setLanguage } from "./i18n.js";
import { parseAddress } from "./listing.js";
import * as live from "./live.js";
import * as overview from "./overview.js";
import * as reference from "./reference.js";
import * as rings from "./rings.js";
import * as transactions from "./transactions.js";
import { hideAll } from "./unmask.js";
import * as sources from "./sources.js";
import * as users from "./users.js";

// A screen is offered when the person holds one of the permissions in `needs`. `badge` picks the
// number shown next to it from the overview, with a tone when the number asks for attention.
// 画面は、本人が `needs` の権限のどれかを持っているときに出す。`badge` は、横に出す数字を概要から選ぶ
// （注意が要る数字には、色を付ける）。
const SCREENS = [
  { id: "overview", title: "Overview", needs: ["read_cases"], render: overview.render },
  { id: "transactions", title: "Transactions", needs: ["read_transactions"], render: transactions.render },
  { id: "cases", title: "Cases", needs: ["read_cases"], render: cases.render, badge: (o) => (o.cases ? [o.cases.open, ""] : null) },
  { id: "rings", title: "Fraud rings", needs: ["read_cases"], render: rings.render },
  {
    id: "disputes",
    title: "Disputes",
    needs: ["read_disputes", "read_own_merchant"],
    render: disputes.render,
    badge: (o) => (o.disputes ? [o.disputes.overdue + o.disputes.due_soon, "bad"] : null),
  },
  { id: "actions", title: "Approvals", needs: ["read_actions"], render: actions.render, badge: (o) => (o.waiting ? [o.waiting, "warn"] : null) },
  { id: "users", title: "Users", needs: ["manage_users"], render: users.render },
  { id: "sources", title: "Source files", needs: ["submit_source_files"], render: sources.render },
  { id: "audit", title: "Audit log", needs: ["read_audit_log"], render: audit.render },
];

const root = document.getElementById("app");
let me = null;
let drawing = 0;
let languageAsked = false;

/**
 * Use a language for the page and say so to the browser (for screen readers and hyphenation).
 *
 * ページの言語を決め、ブラウザにも伝える（スクリーンリーダーと、行の折り返しのため）。
 */
function speak(code) {
  document.documentElement.setAttribute("lang", setLanguage(code));
}

/**
 * The switch between the languages of the console. Choosing one is remembered by the server in a
 * cookie of this browser, and the page is drawn again. Only the console's own words change.
 *
 * コンソールの言語の切り替え。選ぶと、サーバーがこのブラウザの Cookie に覚え、ページを描き直す。
 * 変わるのは、コンソール自身の言葉だけ。
 */
function languageSwitch() {
  const status = h("span", { class: "inline-status" });
  return h(
    "div",
    { class: "language", role: "group", "aria-label": "Language" },
    Object.entries(LANGUAGES).map(([code, name]) =>
      h(
        "button",
        {
          type: "button",
          class: `small plain${code === currentLanguage() ? " on" : ""}`,
          "aria-pressed": String(code === currentLanguage()),
          lang: code,
          onclick: async (event) => {
            if (code === currentLanguage()) return;
            const stored = await busy(event.currentTarget, status, () => post("/api/language", { language: code }));
            if (!stored) return;
            speak(stored.language);
            if (me) start();
            else showLogin();
          },
        },
        raw(name),
      ),
    ),
    status,
  );
}

/**
 * The screens this person is offered. Example: a merchant user -> only the disputes.
 *
 * この人に出す画面。
 */
function offered() {
  return SCREENS.filter((screen) => screen.needs.some((permission) => me.permissions.includes(permission)));
}

/**
 * The name of the product with its mark. In: the tag that carries it ("h1" on the login screen,
 * "div" in the menu).
 *
 * 製品の名前と、そのマーク。入力: それを載せるタグ（ログイン画面では "h1"、メニューでは "div"）。
 */
function brand(tag) {
  return h(
    tag,
    { class: "brand" },
    h("span", { class: "brand-mark" }, icon("brand")),
    h("span", { class: "brand-text" }, h("strong", null, "PaySentry"), h("span", null, "Copilot")),
  );
}

/**
 * The login form. `note` is shown above it (for example after the session ended).
 *
 * ログインのフォーム。`note` は、その上に出す（たとえば、セッションが終わったあと）。
 */
function showLogin(note = "") {
  me = null;
  live.stop();
  hideAll();
  chat.unmount();
  reference.clear();
  const user = h("input", { type: "text", required: true, maxlength: 64, autocomplete: "username", autocapitalize: "none", spellcheck: "false" });
  const password = h("input", { type: "password", required: true, maxlength: 256, autocomplete: "current-password" });
  const enter = h("button", { type: "submit", class: "primary" }, "Log in");
  const status = h("div");
  fill(
    root,
    h(
      "main",
      { class: "login" },
      brand("h1"),
      h("p", { class: "tagline" }, "Evidence-backed Fraud Detection & Dispute Resolution"),
      h("p", { class: "hint" }, "Prototype with synthetic data."),
      languageSwitch(),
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
 * Fetch the numbers next to the menu and write them. A failure leaves the menu as it is.
 * In: how to read (`get` when the person went to a screen, `watch` when the page asks by itself).
 *
 * メニューの横の数字を取ってきて、書く。失敗したら、メニューはそのままにする。
 * 入力: 読み方（本人が画面を移ったときは `get`、ページが自分で尋ねるときは `watch`）。
 */
async function refreshBadges(read = get) {
  let overview;
  try {
    overview = await read("/api/overview");
  } catch {
    return;
  }
  if (!me) return;
  for (const screen of offered()) {
    const holder = document.getElementById(`badge-${screen.id}`);
    const badge = screen.badge ? screen.badge(overview) : null;
    if (!holder) continue;
    if (badge && badge[0] > 0) {
      fill(holder, count(badge[0]));
      holder.setAttribute("class", `nav-count ${badge[1]}`);
    } else {
      fill(holder);
    }
  }
}

/**
 * Draw the screen named by the address (#cases/18321 -> the cases screen with ["18321"];
 * #cases?sort=amount -> the case list sorted by amount). Clear values on screen are removed
 * first. An answer that arrives after the person moved on is ignored.
 *
 * アドレスが指す画面を描く（#cases/18321 → ケースの画面に ["18321"]、#cases?sort=amount → 金額順の一覧）。
 * 画面に出ている平文の値は、先に取り除く。本人がほかの画面に移ったあとで届いた答えは、無視する。
 */
async function route() {
  if (!me) return;
  hideAll();
  live.offScreen();
  const screens = offered();
  const { id, rest, params } = parseAddress(location.hash);
  if (id === "chat") {
    // An address of the copilot (from a link or an earlier version) opens the panel instead.
    // コパイロットのアドレス（リンクや、以前の版のもの）は、代わりに欄を開く。
    chat.open(rest[0] || undefined);
    history.replaceState(null, "", `#${screens.length ? screens[0].id : ""}`);
  }
  const screen = screens.find((candidate) => candidate.id === id) || screens[0];
  const main = document.getElementById("screen");
  for (const link of document.querySelectorAll("nav.menu a")) {
    if (screen && link.getAttribute("href") === `#${screen.id}`) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  if (!screen) {
    fill(main, message("hint", "No screen of this console belongs to your role."));
    return;
  }
  refreshBadges();
  const turn = ++drawing;
  const holder = h("div", { class: "screen-body" });
  if (!main.firstChild) fill(main, message("hint", "Loading…"));
  try {
    await screen.render(holder, me, rest, params);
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
  history.replaceState(null, "", "#");
  showLogin("You are logged out.");
}

/**
 * Ask the server who is logged in and draw the frame, or the login form when nobody is.
 *
 * 誰がログインしているかをサーバーに尋ね、枠を描く。誰もログインしていなければ、ログインのフォームを出す。
 */
async function start() {
  if (!languageAsked) {
    // Asked once, before anything is drawn, so that the login form already speaks the language.
    // 何かを描く前に、1回だけ尋ねる。ログインのフォームから、その言語で出すため。
    const chosen = await get("/api/language").catch(() => null);
    speak(chosen ? chosen.language : "en");
    languageAsked = true;
  }
  try {
    me = await get("/api/me");
  } catch (error) {
    // A 401 already led to the login form (see `onSignedOut`); anything else is shown there.
    // 401 なら、すでにログインのフォームに移っている（`onSignedOut` を参照）。それ以外は、そこに出す。
    if (error.status !== 401) showLogin(error.message);
    return;
  }
  await reference.load();
  const running = await get("/health").catch(() => null);
  const status = h("span", { class: "inline-status" });
  const leave = h("button", { type: "button", class: "nav-item plain", onclick: () => logout(leave, status) }, icon("logout"), "Log out");
  const drawer = h("aside", { id: "copilot", class: "drawer", hidden: true, "aria-label": "Copilot" });
  chat.mount(drawer, me);
  const ask = chat.available()
    ? h("button", { type: "button", class: "nav-item plain", onclick: () => chat.toggle() }, icon("copilot"), "Copilot")
    : null;
  fill(
    root,
    h(
      "div",
      { class: "shell" },
      h(
        "aside",
        { class: "side" },
        brand("div"),
        h(
          "nav",
          { class: "menu", "aria-label": "Screens" },
          offered().map((screen) =>
            h("a", { class: "nav-item", href: `#${screen.id}` }, icon(screen.id), h("span", { class: "nav-title" }, screen.title), h("span", { id: `badge-${screen.id}`, class: "nav-count" })),
          ),
        ),
        ask,
        h(
          "div",
          { class: "who" },
          h("strong", null, me.display_name),
          h("span", { class: "hint" }, `${me.roles.map(words).join(", ")}${me.merchant_id ? ` · ${me.merchant_id}` : ""}`),
          leave,
          status,
          languageSwitch(),
          running
            ? h("span", { class: "env" }, h("span", { class: "dot" }), `${running.env}${/^[0-9a-f]{40}$/.test(running.release || "") ? ` · ${running.release.slice(0, 7)}` : ""}`)
            : null,
        ),
      ),
      h("main", { id: "screen" }),
      h("div", { class: "scrim", onclick: () => chat.close() }),
      drawer,
    ),
  );
  // From here on the numbers next to the menu are asked again every few seconds.
  // ここから先、メニューの横の数字を、数秒ごとに尋ね直す。
  live.onFrame(() => refreshBadges(watch));
  live.start();
  route();
}

onSignedOut(() => {
  if (me) showLogin("Your session has ended. Log in again.");
  else showLogin();
});
window.addEventListener("hashchange", route);
window.addEventListener("keydown", (event) => {
  if (event.key === "Escape") chat.close();
});
start();
