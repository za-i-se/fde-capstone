/**
 * Users and roles, for an administrator: who exists, which roles each person holds, and what a
 * role allows. A role is given or taken away here.
 *
 * The screen only offers what makes sense (no control on one's own row, the merchant role only
 * for a person of a merchant). The rules themselves are in the server, which checks every change
 * again and writes it to the audit log.
 *
 * 利用者と役割。管理者向け: 誰がいるか、それぞれがどの役割を持つか、役割で何ができるか。
 * 役割を付ける・外すのも、ここで行う。
 *
 * 画面は、意味のあるものだけを並べる（自分の行には操作を出さない、加盟店の役割は加盟店の人にだけ）。
 * 決まりそのものはサーバーにある。サーバーは、変更のたびにもう一度確かめ、監査ログに書く。
 */

import { get, post } from "./api.js";
import { busy, fill, h, lead, message, section, table } from "./dom.js";
import { words } from "./format.js";

const MERCHANT_ROLE = "merchant_user";

/**
 * The roles that may still be given to a person. Example: staff who holds "analyst" -> every
 * staff role but "analyst"; a person of a merchant without a role -> ["merchant_user"].
 *
 * その人に、まだ付けられる役割。
 */
export function givable(person, roles) {
  return roles.filter((role) => (role === MERCHANT_ROLE) === Boolean(person.merchant_id) && !person.roles.includes(role));
}

/**
 * The roles of one person as marks, each with a button that takes it away (not on one's own row).
 * Taking a role away asks once more: the small button is easy to hit, and the person loses
 * access at their next request.
 *
 * 1人の役割を、印として並べる。それぞれに、外すボタンを付ける（自分の行には付けない）。
 * 役割を外すときは、もう一度尋ねる: 小さなボタンは押し間違えやすく、相手は次のリクエストから使えなくなるため。
 */
function held(person, own, change, ask) {
  if (!person.roles.length) return h("span", { class: "none" }, "No role");
  return h(
    "span",
    { class: "roles" },
    person.roles.map((role) => {
      const label = `Remove ${words(role)} from ${person.user_id}`;
      const remove = h("button", { type: "button", class: "small plain remove", "aria-label": label, title: "Remove this role", onclick: () => ask(label, (button) => change(button, person, role, false)) }, "×");
      return h("span", { class: "person role" }, words(role), own ? null : remove);
    }),
  );
}

/**
 * The control that gives a person one more role: a list of the roles that fit and a button.
 *
 * 人に役割をもう1つ付ける部品: 当てはまる役割の一覧と、ボタン。
 */
function giving(person, own, roles, change) {
  if (own) return h("span", { class: "none" }, "Nobody changes their own roles");
  const open = givable(person, roles);
  if (!open.length) return h("span", { class: "none" }, "—");
  const choice = h("select", { "aria-label": `Role to give to ${person.user_id}` }, open.map((role) => h("option", { value: role }, words(role))));
  const give = h("button", { type: "button", class: "small", onclick: (event) => change(event.currentTarget, person, choice.value, true) }, "Give role");
  return h("span", { class: "inline-form give" }, choice, give);
}

/**
 * The users screen. In: the element to draw into and the logged-in person.
 *
 * 利用者の画面。入力: 描く先の要素、ログインしている人。
 */
export async function render(main, me) {
  const status = h("div", { class: "said" });

  /**
   * Draw the lists from an answer of the server, with a line about what just happened.
   *
   * サーバーの答えから一覧を描く。いま起きたことを、1行で添える。
   */
  function draw(data, said) {
    const roles = Object.keys(data.roles);

    /**
     * Give or take away one role, then draw the lists the server sent back.
     *
     * 役割を1つ付ける・外す。そのあと、サーバーが返した一覧を描く。
     */
    async function change(button, person, role, give) {
      const id = encodeURIComponent(person.user_id);
      const path = give ? `/api/users/${id}/roles` : `/api/users/${id}/roles/revoke`;
      const after = await busy(button, status, () => post(path, { role }));
      const what = give ? `Gave ${words(role)} to` : `Removed ${words(role)} from`;
      if (after) draw(after, `${what} ${person.user_id}. It holds from their next request and is in the audit log.`);
    }

    /**
     * Ask once more before a role is taken away: the question, a button that does it, one that does not.
     *
     * 役割を外す前に、もう一度尋ねる: 問い、実行するボタン、やめるボタン。
     */
    function ask(question, act) {
      const yes = h("button", { type: "button", class: "danger small", onclick: (event) => act(event.currentTarget) }, "Yes, remove");
      const no = h("button", { type: "button", class: "small", onclick: () => fill(status) }, "Cancel");
      fill(status, h("div", { class: "row confirm", role: "alert" }, h("span", null, `${question}?`), yes, no));
    }

    fill(status, said ? message("ok", said) : null);
    fill(
      main,
      h("h2", null, "Users and roles"),
      h("p", { class: "hint" }, "An administrator manages who holds which role, and sees no case, dispute or payment. A change holds from the person's next request; every change, and every refused one, is written to the audit log."),
      status,
      table(
        [
          { title: "Person", cell: (person) => lead(h("strong", null, person.display_name), person.user_id) },
          { title: "Roles", cell: (person) => held(person, person.user_id === me.user_id, change, ask) },
          { title: "Merchant", cell: (person) => (person.merchant_id ? h("code", null, person.merchant_id) : h("span", { class: "none" }, "Staff")) },
          { title: "Login", cell: (person) => h("span", { class: `badge ${person.active ? "ok" : "bad"}` }, person.active ? "Active" : "Deactivated") },
          { title: "Give a role", cell: (person) => giving(person, person.user_id === me.user_id, roles, change) },
        ],
        data.users,
        "No users.",
      ),
      section(
        "What each role allows",
        table(
          [
            { title: "Role", cell: ([role]) => h("strong", null, words(role)) },
            { title: "Allows", cell: ([, allowed]) => allowed.map(words).join(" · ") },
          ],
          Object.entries(data.roles),
        ),
      ),
    );
  }

  draw(await get("/api/users"));
}
