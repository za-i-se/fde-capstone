/**
 * The audit log, for compliance: the latest entries, newest first. Reading only.
 *
 * 監査ログ。コンプライアンス向け: 最新の記録を、新しい順に。読むだけ。
 */

import { get } from "./api.js";
import { fill, h, table } from "./dom.js";
import { money, plain, when, words } from "./format.js";

/**
 * The audit screen. In: the element to draw into.
 *
 * 監査ログの画面。入力: 描く先の要素。
 */
export async function render(main) {
  const rows = await get("/api/audit?limit=200");
  fill(
    main,
    h("h2", null, "Audit log"),
    h("p", { class: "hint" }, `The latest ${rows.length} entries. Each row is chained to the one before it, so a changed or removed row is detected.`),
    table(
      [
        { title: "#", class: "number", cell: (row) => row.entry_id },
        { title: "When", cell: (row) => when(row.occurred_at) },
        { title: "Who", cell: (row) => row.actor },
        { title: "What", cell: (row) => words(row.action) },
        { title: "Outcome", cell: (row) => h("span", { class: `badge outcome-${row.outcome}` }, words(row.outcome)) },
        { title: "On", cell: (row) => h("code", null, row.resource || "") },
        { title: "Amount", class: "number", cell: (row) => money(row.amount) },
        { title: "Reason and detail", cell: (row) => [row.reason, plain(row.detail)].filter(Boolean).join(" — ") },
      ],
      rows,
      "The audit log is empty.",
    ),
  );
}
