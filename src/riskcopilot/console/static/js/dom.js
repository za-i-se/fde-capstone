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
 */

const SVG = "http://www.w3.org/2000/svg";
const PROPERTIES = new Set(["disabled", "checked", "hidden", "required", "value", "open", "selected"]);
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
    else node.setAttribute(name, value === true ? "" : String(value));
  }
}

/**
 * Add children to an element: nodes as they are, anything else as text. Lists are flattened and
 * empty values are skipped.
 *
 * 要素に子を足す: ノードはそのまま、それ以外は文字として。配列は平らにし、空の値は飛ばす。
 */
function append(node, children) {
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false || child === "") continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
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
 * A table. `columns` is a list of {title, cell, class}; `cell` takes a row and returns text or a node.
 * Out: a <table>, or a hint when there are no rows.
 * Example: table([{title: "Case", cell: (row) => row.case_id}], rows, "No open cases.")
 *
 * 表。`columns` は {title, cell, class} の並び。`cell` は行を受け取り、文字かノードを返す。
 * 出力: <table>。行がなければ、その旨の文。
 */
export function table(columns, rows, empty = "Nothing to show.") {
  if (!rows.length) return h("p", { class: "hint" }, empty);
  const head = h("tr", null, columns.map((column) => h("th", { class: column.class, scope: "col" }, column.title)));
  const body = rows.map((row) =>
    h("tr", null, columns.map((column) => h("td", { class: column.class }, column.cell(row)))),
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
