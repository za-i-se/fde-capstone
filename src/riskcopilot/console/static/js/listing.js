/**
 * The state of a list (what it is sorted by, how it is filtered, which page) lives in the address.
 *
 * A sort header, a filter and a page link are ordinary links to another address; the screen is
 * drawn from the address alone. So the browser's back button, a reload and a copied link all
 * show the same list. These functions touch no page and are tested on their own.
 *
 * 一覧の状態（何で並べているか、どう絞り込んでいるか、何ページ目か）は、アドレスの中に置く。
 *
 * 並べ替えの見出し、絞り込み、ページ送りは、別のアドレスへの普通のリンク。画面は、アドレスだけから描く。
 * だから、ブラウザの「戻る」、再読み込み、コピーしたリンクのどれでも、同じ一覧が出る。
 * ここの関数はページに触れないので、単体でテストしている。
 */

export const PAGE_SIZE = 50;

/**
 * Split an address into the screen, the rest of the path and the list state.
 * Example: "#cases/18321" -> {id: "cases", rest: ["18321"], params: (empty)};
 *          "#cases?sort=amount&in_ring=1" -> {id: "cases", rest: [], params: sort=amount, in_ring=1}.
 *
 * アドレスを、画面の名前、パスの残り、一覧の状態に分ける。
 */
export function parseAddress(hash) {
  const [path, query = ""] = String(hash || "").replace(/^#/, "").split("?");
  const [id = "", ...rest] = path.split("/").map((part) => decodeURIComponent(part));
  return { id, rest: rest.filter(Boolean), params: new URLSearchParams(query) };
}

/**
 * The address of a list with some of its state changed. A value of null, "" or false removes
 * the entry. Any change other than the page goes back to the first page.
 * Example: address("cases", sort=score, {in_ring: 1}) -> "#cases?sort=score&in_ring=1".
 *
 * 状態の一部を変えた、一覧のアドレス。値が null・""・false なら、その項目を消す。
 * ページ以外を変えたときは、最初のページに戻る。
 */
export function address(base, params, changes = {}) {
  const next = new URLSearchParams(params);
  for (const [name, value] of Object.entries(changes)) {
    if (value === null || value === undefined || value === "" || value === false) next.delete(name);
    else next.set(name, String(value));
  }
  if (!("page" in changes)) next.delete("page");
  const text = next.toString();
  return `#${base}${text ? `?${text}` : ""}`;
}

/**
 * What to change when a sort header is chosen: the same column again turns the direction round,
 * another column starts in its usual direction.
 * Example: sorted by score descending, "score" chosen -> {sort: "score", order: "asc"}.
 *
 * 並べ替えの見出しを選んだときに変えるもの: 同じ列をもう一度選ぶと向きが逆になり、
 * 別の列を選ぶと、その列のふつうの向きから始まる。
 */
export function sortChange(current, column, usualOrder = "desc") {
  if (current.sort === column) return { sort: column, order: current.order === "asc" ? "desc" : "asc" };
  return { sort: column, order: usualOrder };
}

/**
 * The page number in the address, at least 1. Example: page=3 -> 3; nothing or nonsense -> 1.
 *
 * アドレスの中のページ番号。1 以上。
 */
export function pageOf(params) {
  const page = Number.parseInt(params.get("page") || "1", 10);
  return Number.isFinite(page) && page > 0 ? page : 1;
}

/**
 * The query string for the API from the list state: only the names the list knows, the page as
 * an offset. Example: (sort=amount, page=2, x=1), ["sort"] -> "sort=amount&limit=50&offset=50".
 *
 * 一覧の状態から、API への問い合わせの文字列を作る: 一覧が知っている名前だけを通し、ページは開始位置にする。
 */
export function apiQuery(params, names, pageSize = PAGE_SIZE) {
  const query = new URLSearchParams();
  for (const name of names) {
    const value = params.get(name);
    if (value) query.set(name, value === "1" ? "true" : value);
  }
  if (pageSize) {
    query.set("limit", String(pageSize));
    query.set("offset", String((pageOf(params) - 1) * pageSize));
  }
  return query.toString();
}

/**
 * Which rows a page shows, as text. Example: (2, 50, 3043) -> "51–100 of 3,043"; (1, 50, 0) -> "0".
 *
 * そのページが何件目から何件目までを出しているかを、文字にする。
 */
export function rangeText(page, pageSize, total) {
  if (!total) return "0";
  const first = (page - 1) * pageSize + 1;
  const last = Math.min(page * pageSize, total);
  return `${first.toLocaleString("en-US")}–${last.toLocaleString("en-US")} of ${total.toLocaleString("en-US")}`;
}
