/**
 * The audit log, for compliance: the latest entries, newest first. Reading only.
 *
 * 監査ログ。コンプライアンス向け: 最新の記録を、新しい順に。読むだけ。
 */

import { get } from "./api.js";
import { chips, fill, h, lead, moment, table } from "./dom.js";
import { eventText, money, plain, shortWhen, when, words } from "./format.js";
import { address } from "./listing.js";

const OUTCOMES = { denied: "Refused", failed: "Failed", done: "Done" };

/**
 * The audit screen. In: the element to draw into, the logged-in person, the rest of the
 * address, and the list state from the address (the outcome to show).
 *
 * 監査ログの画面。入力: 描く先の要素、ログインしている人、アドレスの残りの部分、
 * アドレスの中の一覧の状態（どの結果を出すか）。
 */
export async function render(main, me, rest, params = new URLSearchParams()) {
  const outcome = Object.keys(OUTCOMES).includes(params.get("outcome")) ? params.get("outcome") : "";
  const rows = await get(`/api/audit?limit=200${outcome ? `&outcome=${outcome}` : ""}`);
  fill(
    main,
    h("h2", null, "Audit log"),
    h(
      "div",
      { class: "toolbar" },
      chips([
        { label: "All", href: "#audit", on: !outcome },
        ...Object.entries(OUTCOMES).map(([name, label]) => ({ label, href: address("audit", params, { outcome: outcome === name ? null : name }), on: outcome === name })),
      ]),
      h("span", { class: "hint" }, `The latest ${rows.length} entries. Each row is chained to the one before it, so a changed or removed row is detected.`),
    ),
    table(
      [
        { title: "What", cell: (row) => lead(h("strong", null, words(row.action)), [eventText(row.reason), plain(row.detail)].filter(Boolean).join(" — ")) },
        { title: "Who", cell: (row) => h("span", { class: "person" }, row.actor) },
        { title: "Outcome", cell: (row) => h("span", { class: `badge outcome-${row.outcome}` }, OUTCOMES[row.outcome] || words(row.outcome)) },
        { title: "On", cell: (row) => h("code", null, row.resource || "") },
        { title: "Amount", class: "number", cell: (row) => money(row.amount) },
        { title: "When", cell: (row) => moment(shortWhen(row.occurred_at), when(row.occurred_at)) },
        { title: "#", class: "number", cell: (row) => h("span", { class: "none" }, row.entry_id) },
      ],
      rows,
      "No entry matches.",
    ),
  );
}
