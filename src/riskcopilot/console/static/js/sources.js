/**
 * Source files, for an administrator: hand over a file of transactions or chargebacks, and see
 * what happened to it. The server takes the file unopened; the intake inspects it, takes in what
 * passed, scores transactions at once and writes the outcome, which this screen reads again
 * every few seconds while a file is being read.
 *
 * ソースのファイル。管理者向け: 取引やチャージバックのファイルを渡し、それに何が起きたかを見る。
 * サーバーはファイルを開かずに受け取る。intake が確認し、通ったものを取り込み、取引ならその場で scoring して、
 * 結果を書く。読み取り中のファイルがある間、この画面は数秒ごとに読み直す。
 */

import { get, sendFile } from "./api.js";
import { busy, fill, h, lead, message, section, table } from "./dom.js";
import { count, when, words } from "./format.js";

const MAX_FILE_BYTES = 5 * 1024 * 1024;
const ACCEPT = ".csv,.json,.jsonl,.xml,.txt,.eml,.pdf,.zip";
const LOOK = { received: "warn", taken_in: "ok", refused: "bad", held: "warn", seen_before: "", failed: "bad" };
const AGAIN_MS = 3000;

/**
 * The state of a file as a mark. Example: "taken_in" -> a green "Taken in".
 *
 * ファイルの状態を、印にする。
 */
export function statusMark(status) {
  return h("span", { class: `badge ${LOOK[status] ?? ""}` }, status === "received" ? "Being read" : words(status));
}

/**
 * What the intake found in one file, as short lines: what it was, how many rows went in, what
 * was stopped or protected (by kind, never a value) and why a file was refused or held.
 *
 * intake が、ファイル1つに見つけたもの。短い行で: 何だったか、何行入ったか、何を止めたか・保護したか
 * （種類だけで、値は出さない）、断った・保留した理由。
 */
export function findingsOf(file) {
  const result = file.result || {};
  if (!result.files) return result.why ? [result.why] : [];
  return result.files.flatMap((one) => {
    const lines = [];
    if (one.outcome !== "taken in") lines.push(`${one.name}: ${one.why}`);
    else {
      const ingested = one.ingestion || {};
      lines.push(
        `${words(one.source)}: ${count(one.rows || one.handed_on)} read, ${count(ingested.inserted ?? 0)} added, ` +
          `${count(one.already_known)} already known, ${count(one.rows_suspected_of_fraud)} suspected of fraud.`,
      );
    }
    for (const [level, codes] of Object.entries(one.findings || {})) {
      const named = Object.entries(codes).map(([code, n]) => `${code} ×${n}`);
      if (named.length) lines.push(`${words(level)}: ${named.join(", ")}`);
    }
    return lines;
  });
}

/**
 * What followed the intake: scoring of transactions, or the search index for complaints and
 * policies. Example: {scoring: {stored: 3, alerts: 1}} -> "3 scored, 1 alert";
 * {scoring: {published: 3}} -> "3 sent to the event stream" (the worker scores them);
 * {search: {chunks_added: 4}} -> "4 passages searchable".
 *
 * 取り込みのあとに起きたこと: 取引なら scoring（worker が scoring する場所では、ストリームに出した件数）、
 * 苦情とポリシーなら検索の索引。
 */
export function afterOf(file) {
  const { scoring, search } = file.result || {};
  if (scoring && scoring.published !== undefined) return `${count(scoring.published)} sent to the event stream`;
  if (scoring) return `${count(scoring.stored)} scored, ${count(scoring.alerts)} ${scoring.alerts === 1 ? "alert" : "alerts"}`;
  if (search) return `${count(search.chunks_added)} ${search.chunks_added === 1 ? "passage" : "passages"} searchable`;
  return "—";
}

/**
 * The source files screen. In: the element to draw into, the logged-in person.
 *
 * ソースのファイルの画面。入力: 描く先の要素、ログインしている人。
 */
export async function render(main, me) {
  const status = h("div", { class: "said" });
  const list = h("div");
  const file = h("input", { type: "file", required: true, accept: ACCEPT, "aria-label": "File" });
  const send = h("button", { type: "submit", class: "primary" }, "Hand over the file");

  /**
   * Draw the list, and look again in a few seconds while a file is still being read and the
   * screen is still shown.
   *
   * 一覧を描く。読み取り中のファイルがあり、画面がまだ出ている間は、数秒後にもう一度見る。
   */
  async function refresh() {
    const data = await get("/api/source-files");
    if (!data) return;
    fill(
      list,
      table(
        [
          { title: "File", cell: (one) => lead(h("strong", null, one.name), `${count(Math.ceil(one.size_bytes / 1024))} KB`) },
          { title: "Handed over", cell: (one) => lead(when(one.received_at), one.uploaded_by) },
          { title: "Status", cell: (one) => statusMark(one.status) },
          { title: "What was found", cell: (one) => h("ul", { class: "plain" }, findingsOf(one).map((line) => h("li", null, line))) },
          { title: "Then", cell: afterOf },
        ],
        data.files,
        "No source file has been handed over yet.",
      ),
    );
    if (data.files.some((one) => one.status === "received") && document.body.contains(list)) {
      setTimeout(refresh, AGAIN_MS);
    }
  }

  const form = h(
    "form",
    {
      class: "row",
      onsubmit: async (event) => {
        event.preventDefault();
        const chosen = file.files[0];
        if (chosen.size > MAX_FILE_BYTES) {
          fill(status, message("error", "The file is larger than 5 MB."));
          return;
        }
        const taken = await busy(send, status, () => sendFile(`/api/source-files?name=${encodeURIComponent(chosen.name)}`, chosen));
        if (taken) {
          fill(status, message("ok", "The file was received. It is being inspected now."));
          form.reset();
          refresh();
        }
      },
    },
    file,
    send,
  );
  fill(
    main,
    h("h2", null, "Source files"),
    section(
      "Hand over a file",
      h(
        "p",
        { class: "hint" },
        "Transactions (CSV or JSON), a card network's chargeback file (CSV or XML), device and gateway logs (JSON Lines), complaints (JSON Lines, e-mail or text) or a risk policy (PDF), at most 5 MB, or a zip of them. The file is inspected before anything is taken in: a file with card data in the wrong place or active content is refused, a bad row is stopped, transactions are scored at once and complaints and policies become searchable.",
      ),
      form,
      status,
    ),
    section("Handed over", list),
  );
  await refresh();
}
