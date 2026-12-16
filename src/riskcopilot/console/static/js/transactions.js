/**
 * Every scored transaction, also those that raised no alert: a list that can be narrowed to a
 * band, searched by an ID and sorted, with the reasons of one transaction next to it.
 *
 * An alert is raised from the review threshold on. This screen shows what stayed below it too,
 * so that a person can see why a payment was let through.
 *
 * スコアの付いた取引すべて。アラートにならなかったものも含む: band で絞り込み、ID で探し、並べ替えられる一覧と、
 * その横に出す、取引1件の理由。
 *
 * アラートが出るのは、review のしきい値から。この画面は、それより下に残ったものも見せる。
 * ある支払いが、なぜ通されたのかを、人が確かめられるようにするため。
 */

import { get, watch } from "./api.js";
import { chips, facts, fill, h, lead, message, moment, pager, scoreBar, sortTitle, table, tiles } from "./dom.js";
import { card, count, money, percent, shortWhen, when, words } from "./format.js";
import { PAGE_SIZE, address, apiQuery, pageOf, rangeText, sortChange } from "./listing.js";
import { onScreen } from "./live.js";
import { reason, reasonList } from "./reference.js";

const BANDS = ["none", "review", "high"];
const BAND_LOOK = { none: "badge", review: "badge warn", high: "badge bad" };
const TONES = { none: "", review: "warn", high: "bad" };

/**
 * What a band means for a transaction, in one sentence with the threshold that decides it.
 * Example: ("none", {review_threshold: 0.15, high_threshold: 0.9}) -> "Below 0.15: no alert was raised."
 *
 * band が、その取引にとって何を意味するか。決め手のしきい値を添えて、1文で。
 */
export function bandMeaning(band, limits) {
  if (band === "high") return `At or above ${limits.high_threshold}: an alert in the high band.`;
  if (band === "review") return `From ${limits.review_threshold} to below ${limits.high_threshold}: an alert for review.`;
  return `Below ${limits.review_threshold}: no alert was raised.`;
}

/**
 * The reasons to show for a transaction: none when it raised no alert. Below the review threshold
 * the stored reasons only name what raised the score a little ("this type of transaction carries
 * more risk"), which next to a score of 0.000 reads as if the transaction were risky.
 *
 * 取引について見せる理由。Alert にならなかった取引には見せない。review のしきい値より下では、保存した
 * 理由は、スコアを少し上げたもの（「この種類の取引はリスクが高い」）を挙げるだけで、0.000 の隣にあると、
 * その取引が危ないように読めてしまう。
 */
export function shownReasons(band, codes) {
  return band === "none" ? [] : codes || [];
}

/**
 * A score cut to three decimals, never rounded up: a score just below a threshold must not read
 * as the threshold. Example: 0.149996 -> "0.149"; 0.150002 -> "0.150"; 1 -> "1.000".
 *
 * スコアを小数3桁で切り捨てる。切り上げない: しきい値のすぐ下のスコアが、しきい値に見えてはならないため。
 */
export function cut(value) {
  return (Math.floor(Math.round(Number(value) * 1e6) / 1000) / 1000).toFixed(3);
}

/**
 * The band of a transaction as a badge. / 取引の band を、バッジで。
 */
function bandBadge(band) {
  return h("span", { class: BAND_LOOK[band] || "badge" }, band === "none" ? "No alert" : words(band));
}

/**
 * One transaction next to the list: its score against the thresholds, the reasons, and where it
 * led (a case, a dispute). The record is asked from the server when the row is selected.
 *
 * 一覧の横に出す、取引1件: しきい値と比べたスコア、理由、その先（ケース、異議）。
 * 記録は、行を選んだときにサーバーに尋ねる。
 */
async function summary(panel, row, limits) {
  fill(panel, h("aside", { class: "panel" }, message("hint", "Loading…")));
  let found;
  try {
    found = await get(`/api/transactions/${encodeURIComponent(row.txn_id)}`);
  } catch (error) {
    fill(panel, h("aside", { class: "panel" }, message("error", error.message)));
    return;
  }
  const risk = found.risk || { score: row.score, band: row.band, reason_codes: row.reason_codes };
  fill(
    panel,
    h(
      "aside",
      { class: "panel", "aria-label": `Transaction ${found.txn_id}` },
      h("h3", null, h("code", null, found.txn_id), " ", bandBadge(risk.band)),
      scoreBar(percent(risk.score), cut(risk.score), TONES[risk.band]),
      h("p", { class: "hint" }, bandMeaning(risk.band, limits)),
      facts([
        ["When", when(found.occurred_at)],
        ["Amount", money(found.amount, found.currency)],
        ["Kind", words(found.txn_kind)],
        ["Method", found.payment_method === "upi" ? "UPI" : words(found.payment_method)],
        ["Merchant", h("code", null, found.merchant_id)],
        ["Customer", h("code", null, found.customer_ref)],
        ["Card", card(found.card_last4)],
        ["Case", risk.case_id ? h("a", { href: `#cases/${risk.case_id}` }, risk.case_id) : null],
        ["Dispute", found.disputes.length ? found.disputes.map((dispute) => h("a", { href: `#disputes/${dispute.dispute_id}` }, dispute.dispute_id, " ")) : null],
      ]),
      ...(shownReasons(risk.band, risk.reason_codes).length
        ? [h("h5", null, "Why the score is what it is"), reasonList(risk.reason_codes)]
        : []),
    ),
  );
}

/**
 * The transactions screen. In: the element to draw into, the logged-in person, the rest of the
 * address, and the list state from the address (band, the ID to find, sorting, page).
 *
 * 取引の画面。入力: 描く先の要素、ログインしている人、アドレスの残りの部分、
 * アドレスの中の一覧の状態（band、探す ID、並べ替え、ページ）。
 */
export async function render(main, me, rest, params = new URLSearchParams()) {
  const band = BANDS.includes(params.get("band")) ? params.get("band") : "";
  const find = (params.get("find") || "").trim();
  const counting = `/api/transactions/summary?${apiQuery(params, ["band", "find"], 0)}`;
  const [rows, numbers] = await Promise.all([get(`/api/transactions?${apiQuery(params, ["band", "find", "sort", "order"])}`), get(counting)]);
  const current = { sort: params.get("sort") || "occurred", order: params.get("order") || "desc" };
  const page = pageOf(params);
  const panel = h("div", { class: "split-side" });
  let lines = [];

  /**
   * The title of a column that can be sorted by. / 並べ替えのできる列の見出し。
   */
  const sortable = (title, column) =>
    sortTitle(title, address("transactions", params, sortChange(current, column)), current.sort === column ? current.order : null);

  /**
   * Show one transaction in the panel next to the list and mark its row. / 取引1件を横の欄に出し、その行に印を付ける。
   */
  function select(row) {
    summary(panel, row, numbers);
    for (const line of lines) line.classList.toggle("selected", line.getAttribute("data-id") === row.txn_id);
  }

  const wanted = h("input", { type: "text", maxlength: 64, value: find, placeholder: "T-…, CUST-… or M-…", "aria-label": "Transaction, customer or merchant ID" });
  const search = h(
    "form",
    {
      class: "inline-form",
      onsubmit: (event) => {
        event.preventDefault();
        window.location.hash = address("transactions", params, { find: wanted.value.trim() || null, page: null });
      },
    },
    wanted,
    h("button", { type: "submit", class: "small" }, "Find"),
    find ? h("a", { class: "button small", href: address("transactions", params, { find: null, page: null }) }, "Clear") : null,
  );
  const fresh = h("span", { class: "fresh", role: "status" });
  const listing = table(
    [
      {
        title: "Transaction",
        cell: (row) => lead(h("code", null, row.txn_id), shownReasons(row.band, row.reason_codes).length ? reason(row.reason_codes[0]) : "", row.case_id ? h("a", { class: "badge", href: `#cases/${row.case_id}` }, `Case ${row.case_id}`) : null),
      },
      { title: sortable("Score", "score"), cell: (row) => scoreBar(percent(row.score), cut(row.score), TONES[row.band]) },
      { title: "Band", cell: (row) => bandBadge(row.band) },
      { title: sortable("Amount", "amount"), class: "number strong", cell: (row) => money(row.amount) },
      { title: "Merchant", cell: (row) => h("code", null, row.merchant_id) },
      { title: sortable("When", "occurred"), cell: (row) => moment(shortWhen(row.occurred_at), when(row.occurred_at)) },
    ],
    rows,
    "No transaction matches.",
    (row) => ({
      "data-id": row.txn_id,
      tabindex: 0,
      onclick: () => select(row),
      onkeydown: (event) => {
        if (event.key === "Enter" && event.target === event.currentTarget) select(row);
      },
    }),
  );
  lines = [...listing.querySelectorAll("tbody tr")];

  /**
   * The address of the list narrowed to one band (or to all). / 一覧を、1つの band（または全部）に絞ったアドレス。
   */
  const only = (name) => address("transactions", params, { band: name, page: null });
  fill(
    main,
    h("h2", null, "Transactions"),
    tiles([
      { label: "Scored", value: count(numbers.all), href: only(null), on: !band, note: "every transaction" },
      { label: "No alert", value: count(numbers.none), href: only("none"), on: band === "none", note: `score below ${numbers.review_threshold}` },
      { label: "Review", value: count(numbers.review), tone: "warn", href: only("review"), on: band === "review", note: `from ${numbers.review_threshold}` },
      { label: "High", value: count(numbers.high), tone: "bad", href: only("high"), on: band === "high", note: `from ${numbers.high_threshold}` },
    ]),
    h(
      "div",
      { class: "toolbar" },
      chips([
        { label: "All", href: only(null), on: !band },
        { label: "No alert", href: only("none"), on: band === "none" },
        { label: "Review", href: only("review"), on: band === "review" },
        { label: "High", href: only("high"), on: band === "high" },
      ]),
      search,
      h("span", { class: "hint" }, `${count(numbers.matching)} transactions match. Select a column title to sort.`),
      fresh,
    ),
    h("div", { class: "split" }, h("div", { class: "split-main" }, listing), panel),
    pager(
      rangeText(page, PAGE_SIZE, numbers.matching),
      page > 1 ? address("transactions", params, { page: page - 1 }) : null,
      page * PAGE_SIZE < numbers.matching ? address("transactions", params, { page: page + 1 }) : null,
    ),
  );
  if (rows.length) select(rows[0]);
  else fill(panel);

  // While this list is on screen, its four numbers follow the server. The rows stay as they are:
  // when more transactions match than the list was drawn with, a button says how many, and the
  // person decides when the list is read again.
  // この一覧が出ているあいだ、上の4つの数字はサーバーに合わせて変わる。行は、そのままにする:
  // 一覧を描いたときより多くの取引が合うようになったら、ボタンが件数を知らせ、読み直す時は本人が決める。
  const values = [...main.querySelectorAll(".tile-value")];
  onScreen(async () => {
    if (!main.isConnected) return;
    const now = await watch(counting);
    [now.all, now.none, now.review, now.high].forEach((value, index) => fill(values[index], count(value)));
    const arrived = now.matching - numbers.matching;
    if (arrived > 0) {
      fill(fresh, h("button", { type: "button", class: "small primary", onclick: () => render(main, me, rest, params) }, `${count(arrived)} new — show`));
    }
  });
}
