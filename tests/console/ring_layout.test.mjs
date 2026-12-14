/**
 * Where the nodes of a ring graph are drawn.
 *
 * 不正グループのグラフの節を、どこに描くか。
 */
import assert from "node:assert/strict";
import { test } from "node:test";

import { hubRadius, layout } from "../../src/riskcopilot/console/static/js/ring_layout.js";

const graph = {
  nodes: [
    { id: "DEV_a", type: "shared_device" },
    { id: "DEV_b", type: "shared_device" },
    { id: "C1", type: "customer" },
    { id: "C2", type: "customer" },
    { id: "C3", type: "customer" },
  ],
  edges: [
    { source: "C1", target: "DEV_a" },
    { source: "C2", target: "DEV_a" },
    { source: "C3", target: "DEV_b" },
  ],
};

/**
 * The distance of a point from the centre of a square of this size.
 *
 * この大きさの正方形の中心から、点までの距離。
 */
function fromCentre(point, size) {
  return Math.hypot(point.x - size / 2, point.y - size / 2);
}

test("every node gets a place inside the picture / どの節も、絵の中に場所をもらう", () => {
  const positions = layout(graph, 400);
  assert.equal(positions.size, 5);
  for (const { x, y } of positions.values()) {
    assert.ok(x >= 0 && x <= 400 && y >= 0 && y <= 400);
  }
});

test("links sit inside, customers around them / つながりは内側、顧客はその周り", () => {
  const positions = layout(graph, 400);
  assert.ok(Math.abs(fromCentre(positions.get("DEV_a"), 400) - 80) < 1e-9);
  assert.ok(Math.abs(fromCentre(positions.get("C1"), 400) - 176) < 1e-9);
});

test("a single link is drawn in the centre / つながりが1つなら、中心に描く", () => {
  const one = { nodes: [{ id: "DEV_a", type: "shared_device" }, { id: "C1", type: "customer" }], edges: [{ source: "C1", target: "DEV_a" }] };
  assert.deepEqual(layout(one, 400).get("DEV_a"), { x: 200, y: 200 });
});

test("customers of the same link are drawn next to each other / 同じつながりの顧客は、隣り合う", () => {
  const positions = layout(graph, 400);
  const near = Math.hypot(positions.get("C1").x - positions.get("C2").x, positions.get("C1").y - positions.get("C2").y);
  const far = Math.hypot(positions.get("C1").x - positions.get("C3").x, positions.get("C1").y - positions.get("C3").y);
  assert.ok(near <= far);
});

test("the same graph always gives the same picture / 同じグラフからは、いつも同じ絵ができる", () => {
  assert.deepEqual([...layout(graph, 400)], [...layout(graph, 400)]);
});

test("an edge to a node that is not shown is ignored / 出していない節への線は、無視する", () => {
  const extra = { ...graph, edges: [...graph.edges, { source: "C9", target: "DEV_a" }, { source: "C1", target: "DEV_z" }] };
  assert.equal(layout(extra, 400).size, 5);
});

test("a link more customers share is drawn larger, within limits / 共有する顧客が多いつながりほど大きく描く（上限つき）", () => {
  assert.equal(hubRadius(4), 10);
  assert.equal(hubRadius(170), 21);
  assert.equal(hubRadius(100000), 22);
  assert.equal(hubRadius(undefined), 8);
});
