/**
 * Where the nodes of a ring graph go. No page is touched here, so the layout is tested on its own.
 *
 * The graph of a ring has two kinds of nodes: the links (a shared device, a device family, a
 * beneficiary account, a subnet) and the customers who used them. Links go on an inner circle,
 * customers on an outer one, each customer placed near the links it used, so most lines are
 * short. The same graph always gives the same picture (nothing is random).
 *
 * 不正グループのグラフで、節をどこに置くか。ここではページに触れないので、配置は単体でテストしている。
 *
 * グラフの節は2種類: つながり（共有された端末、端末の系統、受取口座、サブネット）と、それを使った顧客。
 * つながりを内側の円に、顧客を外側の円に置く。顧客は、自分が使ったつながりの近くに置くので、線の多くは短くなる。
 * 同じグラフからは、いつも同じ絵ができる（乱数を使わない）。
 */

/**
 * The positions of all nodes.
 * In: graph = {nodes: [{id, type}], edges: [{source, target}]} (source is a customer, target a
 * link) and the side of the square to draw in. Out: a Map from node ID to {x, y}.
 * Example: one link and two customers on a 400 square -> the link at the centre (200, 200),
 * the customers on a circle of radius 176 around it.
 *
 * すべての節の位置。
 * 入力: グラフ（source が顧客、target がつながり）と、描く正方形の1辺。出力: 節の ID から {x, y} への Map。
 */
export function layout(graph, size) {
  const centre = size / 2;
  const hubs = graph.nodes.filter((node) => node.type !== "customer");
  const customers = graph.nodes.filter((node) => node.type === "customer");
  const positions = new Map();
  const angles = new Map();
  hubs.forEach((hub, index) => {
    const angle = (2 * Math.PI * index) / Math.max(hubs.length, 1) - Math.PI / 2;
    const radius = hubs.length === 1 ? 0 : size * 0.2;
    angles.set(hub.id, angle);
    positions.set(hub.id, { x: centre + radius * Math.cos(angle), y: centre + radius * Math.sin(angle) });
  });
  // The direction of a customer is the mean direction of the links it used.
  // 顧客の向きは、その顧客が使ったつながりの向きの平均。
  const pull = new Map(customers.map((customer) => [customer.id, { x: 0, y: 0 }]));
  for (const edge of graph.edges) {
    const towards = pull.get(edge.source);
    if (!towards || !angles.has(edge.target)) continue;
    towards.x += Math.cos(angles.get(edge.target));
    towards.y += Math.sin(angles.get(edge.target));
  }
  const ordered = customers
    .map((customer) => {
      const towards = pull.get(customer.id);
      return { id: customer.id, angle: Math.atan2(towards.y, towards.x) };
    })
    .sort((a, b) => a.angle - b.angle || a.id.localeCompare(b.id));
  ordered.forEach((customer, index) => {
    const angle = (2 * Math.PI * index) / Math.max(ordered.length, 1) - Math.PI;
    positions.set(customer.id, {
      x: centre + size * 0.44 * Math.cos(angle),
      y: centre + size * 0.44 * Math.sin(angle),
    });
  });
  return positions;
}

/**
 * The radius of a link's circle: larger for a link more customers share, within 8 to 22.
 * Example: 4 customers -> 10; 170 customers -> 21.
 *
 * つながりの円の半径: 共有している顧客が多いほど大きい（8〜22）。
 */
export function hubRadius(customers) {
  return Math.round(Math.min(22, 8 + Math.sqrt(Math.max(customers || 0, 0))));
}
