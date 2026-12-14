/**
 * Fraud rings: the list, and one ring with its summary and its graph.
 *
 * 不正グループ: 一覧と、グループ1つの要約・グラフ。
 */

import { get } from "./api.js";
import { facts, fill, h, lead, moment, s, section, table } from "./dom.js";
import { money, plain, shortWhen, when, words } from "./format.js";
import { hubRadius, layout } from "./ring_layout.js";

const SIZE = 640;
const LINK_NAMES = {
  shared_device: "Shared device",
  device_family: "Device family",
  mule_beneficiary: "Beneficiary account",
  declines_burst: "Subnet with a burst of declines",
};

/**
 * The list of rings, largest first. / 不正グループの一覧。大きい順。
 */
async function list(main) {
  const rings = await get("/api/rings");
  fill(
    main,
    h("h2", null, "Fraud rings"),
    table(
      [
        {
          title: "Ring",
          cell: (row) =>
            lead(
              h("a", { href: `#rings/${row.ring_id}` }, row.ring_id),
              Object.entries(row.summary.links || {}).map(([kind, n]) => `${n} × ${(LINK_NAMES[kind] || words(kind)).toLowerCase()}`).join(", "),
            ),
        },
        { title: "Customers", class: "number strong", cell: (row) => row.customers },
        { title: "Transactions", class: "number", cell: (row) => row.transactions },
        { title: "Alerts", class: "number", cell: (row) => row.alerts },
        { title: "Merchants", class: "number", cell: (row) => row.merchants },
        { title: "First seen", cell: (row) => moment(shortWhen(row.first_seen), when(row.first_seen)) },
        { title: "Last seen", cell: (row) => moment(shortWhen(row.last_seen), when(row.last_seen)) },
      ],
      rings,
      "No ring was detected.",
    ),
  );
}

/**
 * The graph of a ring as an SVG picture: links inside, customers around them. Selecting a link
 * (click, or Enter on the keyboard) keeps only its lines bright.
 *
 * 不正グループのグラフを、SVG の絵にする: つながりを内側に、顧客をその周りに。
 * つながりを選ぶと（クリック、またはキーボードの Enter）、その線だけが明るく残る。
 */
function drawGraph(graph) {
  const positions = layout(graph, SIZE);
  const lines = graph.edges.map((edge) => {
    const from = positions.get(edge.source);
    const to = positions.get(edge.target);
    return s("line", { x1: from.x, y1: from.y, x2: to.x, y2: to.y, class: "edge", "data-hub": edge.target });
  });
  const picture = s("svg", {
    viewBox: `0 0 ${SIZE} ${SIZE}`,
    class: "graph",
    role: "img",
    "aria-label": `Graph of ${graph.customers_shown} customers and the links they share`,
  });

  /**
   * Keep the lines of one link bright and dim the others; selecting it again shows all.
   *
   * つながり1つの線を明るく残し、ほかを薄くする。もう一度選ぶと、すべてを見せる。
   */
  function select(hubId) {
    const chosen = picture.getAttribute("data-selected") === hubId ? "" : hubId;
    picture.setAttribute("data-selected", chosen);
    for (const line of lines) line.classList.toggle("dim", Boolean(chosen) && line.getAttribute("data-hub") !== chosen);
  }

  const customers = graph.nodes
    .filter((node) => node.type === "customer")
    .map((node) => {
      const at = positions.get(node.id);
      return s("circle", { cx: at.x, cy: at.y, r: 4, class: "node customer" }, s("title", null, node.id));
    });
  const hubs = graph.nodes
    .filter((node) => node.type !== "customer")
    .map((node) => {
      const at = positions.get(node.id);
      const label = `${LINK_NAMES[node.type] || words(node.type)} ${node.id}: ${node.customers} customers. ${plain(node.detail)}`;
      return s(
        "circle",
        {
          cx: at.x,
          cy: at.y,
          r: hubRadius(node.customers),
          class: `node hub ${node.type}`,
          tabindex: 0,
          role: "button",
          "aria-label": label,
          onclick: () => select(node.id),
          onkeydown: (event) => {
            if (event.key === "Enter" || event.key === " ") {
              event.preventDefault();
              select(node.id);
            }
          },
        },
        s("title", null, label),
      );
    });
  picture.append(...lines, ...customers, ...hubs);
  const legend = h(
    "ul",
    { class: "legend" },
    Object.entries(LINK_NAMES).map(([type, name]) => h("li", null, h("span", { class: `swatch ${type}` }), name)),
    h("li", null, h("span", { class: "swatch customer" }), "Customer"),
  );
  return h(
    "figure",
    null,
    picture,
    legend,
    h(
      "figcaption",
      { class: "hint" },
      `Showing ${graph.customers_shown} of ${graph.customers_total} customers (those with the most links). `,
      "Select a link to see only its lines; point at a node for its ID.",
    ),
  );
}

/**
 * One ring: the numbers, the evidence sentences, the links, the merchants and the graph.
 *
 * 不正グループ1つ: 数字、証拠の文、つながり、加盟店、グラフ。
 */
async function detail(main, ringId) {
  const ring = await get(`/api/rings/${encodeURIComponent(ringId)}`);
  const summary = ring.summary || {};
  const links = ring.graph.nodes.filter((node) => node.type !== "customer");
  fill(
    main,
    h("p", { class: "crumb" }, h("a", { href: "#rings" }, "← Fraud rings")),
    h("div", { class: "title-row" }, h("h2", null, ring.ring_id), h("span", { class: "badge" }, words(ring.status))),
    facts([
      ["Customers", ring.customers],
      ["Transactions", ring.transactions],
      ["Alerts", ring.alerts],
      ["Merchants", ring.merchants],
      ["Total amount", money(summary.amount_total)],
      ["Median amount", money(summary.amount_median)],
      ["Duration", summary.duration_minutes === undefined ? null : `${summary.duration_minutes} minutes`],
      ["First seen", when(ring.first_seen)],
      ["Last seen", when(ring.last_seen)],
      ["Card ranges (BIN)", plain(summary.card_ranges)],
    ]),
    section("Why this is one ring", h("ul", null, (summary.evidence || []).map((sentence) => h("li", null, sentence)))),
    section("Graph", drawGraph(ring.graph)),
    section(
      "Links",
      table(
        [
          { title: "Kind", cell: (row) => LINK_NAMES[row.type] || words(row.type) },
          { title: "Token", cell: (row) => h("code", null, row.id) },
          { title: "Customers", class: "number", cell: (row) => row.customers },
          { title: "Detail", cell: (row) => plain(row.detail) },
        ],
        links,
        "No links.",
      ),
    ),
    section(
      "Merchants with the most transactions",
      table(
        [
          { title: "Merchant", cell: (row) => h("code", null, row.merchant_id) },
          { title: "Transactions", class: "number", cell: (row) => row.transactions },
        ],
        summary.top_merchants || [],
        "No merchants.",
      ),
    ),
  );
}

/**
 * The rings screen. In: the element to draw into, the logged-in person, the rest of the address.
 *
 * 不正グループの画面。入力: 描く先の要素、ログインしている人、アドレスの残りの部分。
 */
export function render(main, me, [ringId] = []) {
  return ringId ? detail(main, ringId) : list(main);
}
