/**
 * Building the page from text only.
 *
 * Everything the console shows comes from the API: notes written by people, text read out of
 * uploaded documents, sentences written by a language model. None of it may ever be read as
 * HTML. So this module is the only way the console creates elements, and it has no path that
 * takes an HTML string: text always becomes a text node.
 *
 * ページを、文字だけから組み立てる。
 *
 * コンソールが見せるものは、すべて API から来る: 人が書いたメモ、アップロードされた文書から読み取った文章、
 * 言語モデルが書いた文。どれも、HTML として解釈させてはいけない。だから、コンソールが要素を作る方法は
 * このモジュールだけで、ここには HTML の文字列を受け取る道がない: 文字は、必ずテキストのノードになる。
 *
 * The same narrow path gives the console its language: every text put on the page here passes
 * through `t` (see i18n.js). Text inside <pre>, <code> and <textarea>, and text wrapped in
 * `raw`, is put on the page as it is, because it comes from the records and is never translated.
 *
 * この1本の道が、コンソールの言語も決める: ここでページに出す文字は、すべて `t` を通る（i18n.js を参照）。
 * <pre>・<code>・<textarea> の中の文字と、`raw` で包んだ文字は、そのまま出す。記録から来た文字で、訳さないため。
 */

import { t } from "./i18n.js";

const SVG = "http://www.w3.org/2000/svg";
const PROPERTIES = new Set(["disabled", "checked", "hidden", "required", "value", "open", "selected"]);
// Attributes that a person reads or hears, and elements whose text is shown as stored.
// 人が読む・聞く属性と、文字を保存してあるまま出す要素。
const SPOKEN = new Set(["placeholder", "title", "aria-label", "alt"]);
const AS_STORED = new Set(["pre", "code", "textarea"]);
const FORBIDDEN = new Set(["innerHTML", "outerHTML", "style", "srcdoc"]);

/**
 * Set attributes, properties and event handlers on an element.
 * Example: apply(button, {class: "primary", disabled: true, onclick: send}).
 *
 * 要素に、属性・プロパティ・イベントの処理を設定する。
 */
function apply(node, props) {
  for (const [name, value] of Object.entries(props || {})) {
    if (FORBIDDEN.has(name)) throw new Error(`${name} is not allowed in the console`);
    if (value === null || value === undefined || value === false) continue;
    if (name.startsWith("on") && typeof value === "function") node.addEventListener(name.slice(2), value);
    else if (name === "class") node.setAttribute("class", value);
    else if (PROPERTIES.has(name) && !(node instanceof SVGElement)) node[name] = value;
    else node.setAttribute(name, value === true ? "" : SPOKEN.has(name) ? t(String(value)) : String(value));
  }
}

/**
 * Add children to an element: nodes as they are, anything else as text. Lists are flattened and
 * empty values are skipped.
 *
 * 要素に子を足す: ノードはそのまま、それ以外は文字として。配列は平らにし、空の値は飛ばす。
 */
function append(node, children) {
  const stored = AS_STORED.has(node.localName);
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false || child === "") continue;
    node.append(child instanceof Node ? child : document.createTextNode(stored ? String(child) : t(String(child))));
  }
}

/**
 * Create an HTML element. Example: h("p", {class: "hint"}, "No cases.") -> <p class="hint">No cases.</p>
 *
 * HTML の要素を作る。
 */
export function h(tag, props, ...children) {
  const node = document.createElement(tag);
  apply(node, props);
  append(node, children);
  return node;
}

/**
 * Text that is shown exactly as it is, in every language: what a person or the model wrote.
 * Example: h("p", null, raw(note.body)).
 *
 * どの言語でも、そのまま出す文字: 人やモデルが書いたもの。
 */
export function raw(text) {
  return document.createTextNode(String(text ?? ""));
}

/**
 * Create an SVG element. Example: s("circle", {cx: 10, cy: 10, r: 4}).
 *
 * SVG の要素を作る。
 */
export function s(tag, props, ...children) {
  const node = document.createElementNS(SVG, tag);
  apply(node, props);
  append(node, children);
  return node;
}

/**
 * Replace everything inside an element with new children, and return the element.
 *
 * 要素の中身を、新しい子で置き換える。要素を返す。
 */
export function fill(node, ...children) {
  node.replaceChildren();
  append(node, children);
  return node;
}

/**
 * A table. `columns` is a list of {title, cell, class}; `title` is text or a node (a sort link),
 * `cell` takes a row and returns text or a node. `rowProps` may give each row attributes and
 * handlers (a class for the selected row, a click).
 * Out: a <table>, or a hint when there are no rows.
 * Example: table([{title: "Case", cell: (row) => row.case_id}], rows, "No open cases.")
 *
 * 表。`columns` は {title, cell, class} の並び。`title` は文字かノード（並べ替えのリンク）、
 * `cell` は行を受け取り、文字かノードを返す。`rowProps` で、行ごとに属性や処理を付けられる
 * （選んだ行のクラス、クリック）。出力: <table>。行がなければ、その旨の文。
 */
export function table(columns, rows, empty = "Nothing to show.", rowProps = null) {
  if (!rows.length) return h("p", { class: "hint" }, empty);
  const head = h("tr", null, columns.map((column) => h("th", { class: column.class, scope: "col" }, column.title)));
  const body = rows.map((row) =>
    h("tr", rowProps ? rowProps(row) : null, columns.map((column) => h("td", { class: column.class }, column.cell(row)))),
  );
  return h("div", { class: "table-wrap" }, h("table", null, h("thead", null, head), h("tbody", null, body)));
}

/**
 * A list of facts as name and value pairs. Pairs whose value is empty are left out.
 * Example: facts([["Status", "open"], ["Ring", null]]) shows only the status.
 *
 * 事実の一覧を、名前と値の組で表す。値が空の組は出さない。
 */
export function facts(pairs) {
  const shown = pairs.filter(([, value]) => value !== null && value !== undefined && value !== "");
  return h("dl", { class: "facts" }, shown.map(([name, value]) => [h("dt", null, name), h("dd", null, value)]));
}

/**
 * A titled block of a screen.
 *
 * 画面の、見出しつきのひとかたまり。
 */
export function section(title, ...children) {
  return h("section", { class: "block" }, h("h3", null, title), children);
}

/**
 * A message line: kind is "error", "ok" or "hint". It is announced to screen readers.
 *
 * メッセージの1行: 種類は "error"、"ok"、"hint"。スクリーンリーダーにも読み上げられる。
 */
export function message(kind, text) {
  return h("p", { class: kind, role: kind === "error" ? "alert" : "status" }, text);
}

/**
 * Run an action from a button: the button is disabled while it runs, and a failure is shown in `status`.
 * In: the button, the element for the message, an async function. Out: what the function returned,
 * or undefined after a failure.
 *
 * ボタンから処理を動かす: 動いている間はボタンを押せなくし、失敗は `status` に出す。
 * 出力: 関数の戻り値。失敗したときは undefined。
 */
export async function busy(button, status, work) {
  button.disabled = true;
  fill(status, message("hint", "Working…"));
  try {
    const result = await work();
    fill(status);
    return result;
  } catch (error) {
    fill(status, message("error", error.message));
    return undefined;
  } finally {
    button.disabled = false;
  }
}

// The drawings of the icons: [element, attributes] for a 24 by 24 picture, drawn as lines.
// アイコンの絵: 24×24 の絵のための [要素, 属性]。線で描く。
const ICONS = {
  overview: [["path", { d: "M4 20V10M10 20V4M16 20v-7M21 20H3" }]],
  cases: [["path", { d: "M4 6h16M4 12h16M4 18h10" }]],
  transactions: [["path", { d: "M4 8h13l-3-3M20 16H7l3 3" }]],
  rings: [
    ["circle", { cx: 6, cy: 12, r: 2.5 }],
    ["circle", { cx: 18, cy: 6, r: 2.5 }],
    ["circle", { cx: 18, cy: 18, r: 2.5 }],
    ["path", { d: "M8.2 10.9l7.6-3.8M8.2 13.1l7.6 3.8" }],
  ],
  disputes: [["path", { d: "M7 3h7l5 5v13H7zM14 3v5h5M10 13h6M10 17h6" }]],
  actions: [["path", { d: "M4 4h16v16H4zM8 12l3 3 5-6" }]],
  copilot: [["path", { d: "M4 5h16v11H10l-5 4v-4H4z" }]],
  brand: [["path", { d: "M12 3l7 3v6c0 4.4-3 7.5-7 9-4-1.5-7-4.6-7-9V6z" }], ["path", { d: "M9 12l2.2 2.2L15 10.4" }]],
  users: [
    ["circle", { cx: 9, cy: 8, r: 3.2 }],
    ["path", { d: "M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6M16 5.2a3.2 3.2 0 010 5.6M17.5 14.3c2 .8 3.5 2.9 3.5 5.7" }],
  ],
  audit: [
    ["circle", { cx: 12, cy: 12, r: 9 }],
    ["path", { d: "M12 7v5l3 2" }],
  ],
  logout: [["path", { d: "M10 4H5v16h5M14 8l4 4-4 4M18 12H9" }]],
  close: [["path", { d: "M6 6l12 12M18 6L6 18" }]],
};

/**
 * A small line icon. It is decoration: the text next to it says what the control does.
 * Example: icon("cases").
 *
 * 小さな線のアイコン。飾りなので、何をする部品かは、隣の文字が伝える。
 */
export function icon(name) {
  const parts = (ICONS[name] || []).map(([tag, attrs]) => s(tag, attrs));
  return s("svg", { viewBox: "0 0 24 24", class: "icon", "aria-hidden": "true" }, parts);
}

/**
 * A row of numbers at a glance. `items` is a list of {label, value, tone, href, on, note, lead};
 * with `href` a tile is a link (to the list filtered to that number), `on` marks the filter in
 * use, `note` is a short line under the number, and `lead` makes the number larger.
 * Example: tiles([{label: "Open cases", value: "5,800"}, {label: "Overdue", value: 40, tone: "bad"}]).
 *
 * ひと目で分かる数字の並び。`items` は {label, value, tone, href, on, note, lead} の並び。
 * `href` があるタイルはリンク（その数字で絞り込んだ一覧へ）。`on` は、いま使っている絞り込みを示す。
 * `note` は数字の下の短い1行。`lead` は、数字を大きくする。
 */
export function tiles(items) {
  return h(
    "div",
    { class: "tiles" },
    items.map((item) =>
      h(
        item.href ? "a" : "div",
        {
          class: `tile${item.tone ? ` ${item.tone}` : ""}${item.on ? " on" : ""}${item.lead ? " lead" : ""}`,
          href: item.href,
          "aria-current": item.on ? "true" : null,
        },
        h("span", { class: "tile-label" }, item.label),
        h("strong", { class: "tile-value" }, item.value),
        item.note ? h("span", { class: "tile-note" }, item.note) : null,
      ),
    ),
  );
}

/**
 * A row of filters as links. `items` is a list of {label, href, on}; `on` marks the ones in use.
 * Example: chips([{label: "All", href: "#cases", on: true}, {label: "In a ring", href: "#cases?in_ring=1"}]).
 *
 * 絞り込みを、リンクの並びで。`items` は {label, href, on} の並び。`on` は、いま使っているものを示す。
 */
export function chips(items) {
  return h(
    "div",
    { class: "chips", role: "group", "aria-label": "Filters" },
    items.map((item) => h("a", { class: item.on ? "chip on" : "chip", href: item.href, "aria-current": item.on ? "true" : null }, item.label)),
  );
}

/**
 * The title of a sortable column: a link that sorts by it, with an arrow when the list is sorted by it.
 * In: the title, the address to go to, and "asc", "desc" or null.
 *
 * 並べ替えのできる列の見出し: その列で並べ替えるリンク。いまその列で並んでいれば、矢印を付ける。
 */
export function sortTitle(title, href, direction) {
  const state = direction === "asc" ? "ascending" : direction === "desc" ? "descending" : null;
  return h(
    "a",
    { class: `sort${direction ? " on" : ""}`, href, title: state ? `Sorted ${state}. Select to turn round.` : "Select to sort" },
    title,
    direction ? h("span", { class: "arrow", "aria-hidden": "true" }, direction === "asc" ? " ▲" : " ▼") : null,
  );
}

/**
 * The links to the page before and after, with what the page shows.
 * In: the text ("51–100 of 3,043"), the address of the page before and of the page after (null when there is none).
 *
 * 前のページと次のページへのリンクと、そのページが出している範囲。
 */
export function pager(text, before, after) {
  return h(
    "nav",
    { class: "pager", "aria-label": "Pages" },
    before ? h("a", { class: "button", href: before }, "← Previous") : h("span", { class: "button off" }, "← Previous"),
    h("span", { class: "hint" }, text),
    after ? h("a", { class: "button", href: after }, "Next →") : h("span", { class: "button off" }, "Next →"),
  );
}

/**
 * A score as a short bar with its number. The bar is drawn with SVG attributes, because the page
 * allows no inline style. Example: scoreBar(0.72, 72, "0.720").
 *
 * スコアを、短い棒と数字で。棒は SVG の属性で描く（このページは、インラインのスタイルを許していないため）。
 */
export function scoreBar(share, text, tone = "") {
  return h(
    "span",
    { class: "score" },
    s(
      "svg",
      { viewBox: "0 0 100 6", class: "bar", preserveAspectRatio: "none", "aria-hidden": "true" },
      s("rect", { x: 0, y: 0, width: 100, height: 6, rx: 3, class: "track" }),
      s("rect", { x: 0, y: 0, width: share, height: 6, rx: 3, class: `fill ${tone}` }),
    ),
    h("span", { class: "score-text" }, text),
  );
}

/**
 * The first cell of a list row: what the row is, in two lines. The title carries the link and
 * any marks (a "Ring" badge); the line below says the most useful thing about it.
 * Example: lead(h("a", {href: "#cases/1"}, "Case 1"), "The same amount twice", badge).
 *
 * 一覧の行の最初のセル: その行が何であるかを、2行で。上の行にリンクと印（「Ring」のバッジなど）、
 * 下の行に、その行についていちばん役に立つことを書く。
 */
export function lead(title, below, ...marks) {
  return h(
    "div",
    { class: "lead" },
    h("div", { class: "lead-title" }, title, marks),
    below ? h("div", { class: "lead-sub", title: typeof below === "string" ? below : null }, below) : null,
  );
}

/**
 * A moment in the short form of a list, with the full moment as a tooltip.
 * In: the short text and the full text. Example: moment("1 Dec, 23:37", "2026-12-01 23:37 UTC").
 *
 * 一覧用の短い時点。完全な時点は、ツールチップに出す。
 */
export function moment(short, full) {
  return h("time", { class: "nowrap", title: full }, short);
}
