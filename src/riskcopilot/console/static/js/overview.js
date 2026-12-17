/**
 * Overview: the risk numbers for the people who do the work. Alert volume, the false positive
 * rate, the backlog of cases and its age, the dispute win rate, deadlines at risk and the health
 * of the release that scores now, over the last 7, 30 or 90 days. A person who does not read
 * disputes gets the same screen without the dispute numbers.
 *
 * The numbers come from one request and are counted on the server from the same views the
 * Grafana dashboard reads. This file only draws them. The charts are SVG drawn with attributes,
 * because the page allows no inline style.
 *
 * Overview: 仕事をする人のための、リスクの数字。alert の件数、false positive rate、ケースの滞留と経過日数、
 * dispute の勝率、危ない期限、いま採点しているリリースの健康。直近 7・30・90 日で見る。
 * dispute を読めない人には、dispute の数字を除いた同じ画面を出す。
 *
 * 数字は1回のリクエストで届く。サーバーが、Grafana のダッシュボードと同じ view から数える。
 * このファイルは、描くだけ。グラフは、属性で描く SVG（このページは、インラインのスタイルを許していないため）。
 */

import { get } from "./api.js";
import { chips, facts, fill, h, s, section, table, tiles } from "./dom.js";
import { count } from "./format.js";
import { reason } from "./reference.js";

const PERIODS = [7, 30, 90];
const DAY = 86400000;

/**
 * A share between 0 and 1 as a percentage with one decimal. Example: 0.1493 -> "14.9%"; null -> "–".
 *
 * 0〜1 の割合を、小数1桁のパーセントで。値がなければ "–"。
 */
function rate(share) {
  return share === null || share === undefined ? "–" : `${(share * 100).toFixed(1)}%`;
}

/**
 * A day as a short label. Example: "2026-11-02" -> "2 Nov".
 *
 * 日を、短いラベルで。
 */
function dayLabel(iso) {
  return new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
}

/**
 * How many cases a number of alerts came from. Example: 978 -> "in 978 cases"; 1 -> "in 1 case".
 *
 * その alert が、いくつのケースのものか。
 */
export function inCases(cases) {
  return `in ${count(cases)} ${cases === 1 ? "case" : "cases"}`;
}

/**
 * A share with the number of alerts behind it. Example: (0.855, 3706) -> "85.5% (3,706 alerts)"; (null, 0) -> "–".
 *
 * 割合と、そのもとになった alert の件数。
 */
export function ofAlerts(share, alerts) {
  return share === null ? "–" : `${rate(share)} (${count(alerts)} ${alerts === 1 ? "alert" : "alerts"})`;
}

/**
 * Horizontal bars, one for each row: a name, a bar as long as its share of the largest value, the value.
 * In: [{name, value, tone, note}]; `note` is a smaller line under the name. `sentences` when the names
 * are whole sentences, which then get more room and may wrap.
 * Example: bars([{name: "over 14 days", value: 2135}, {name: "under 1 day", value: 279}]).
 *
 * 横向きの棒。行ごとに1本: 名前、いちばん大きい値に対する長さの棒、値。`note` は、名前の下の小さな1行。
 */
function bars(rows, sentences = false) {
  const most = Math.max(1, ...rows.map((row) => row.value));
  return h(
    "div",
    { class: sentences ? "hbars sentences" : "hbars" },
    rows.map((row) =>
      h(
        "div",
        { class: "hbar" },
        h("span", { class: "hbar-name" }, row.name, row.note ? h("span", { class: "hbar-note" }, row.note) : null),
        s(
          "svg",
          { viewBox: "0 0 100 8", class: "hbar-line", preserveAspectRatio: "none", "aria-hidden": "true" },
          s("rect", { x: 0, y: 0, width: 100, height: 8, rx: 2, class: "track" }),
          s("rect", { x: 0, y: 0, width: (row.value / most) * 100, height: 8, rx: 2, class: `fill ${row.tone || ""}` }),
        ),
        h("span", { class: "hbar-value" }, count(row.value)),
      ),
    ),
  );
}

/**
 * Alerts a day as stacked columns: the high band on the review band. Every day of the period has
 * a place, also one without alerts, so that a quiet day looks quiet.
 * In: [{day, high, review}], the first and the last day of the period.
 *
 * 日ごとの alert を、積み上げた柱で: review の上に high。期間のどの日にも場所がある。alert のない日も
 * 場所を持つので、静かな日は、静かに見える。
 */
function dayColumns(byDay, first, last) {
  const found = new Map(byDay.map((row) => [row.day, row]));
  const days = [];
  for (let at = first; at <= last; at += DAY) {
    const day = new Date(at).toISOString().slice(0, 10);
    days.push(found.get(day) || { day, high: 0, review: 0 });
  }
  // Days before the first alert are left out: a period longer than the data would be mostly blank.
  // 最初の alert より前の日は、出さない。データより長い期間を選ぶと、ほとんどが空白になるため。
  const begun = days.findIndex((row) => row.high + row.review > 0);
  days.splice(0, Math.max(0, begun));
  const most = Math.max(1, ...days.map((row) => row.high + row.review));
  const width = 100 / days.length;
  const columns = days.map((row, index) => {
    const review = (row.review / most) * 100;
    const high = (row.high / most) * 100;
    const x = index * width + width * 0.12;
    return s(
      "g",
      null,
      s("title", null, `${dayLabel(row.day)}: ${count(row.high)} high, ${count(row.review)} review`),
      s("rect", { x, y: 100 - review, width: width * 0.76, height: review, class: "column review" }),
      s("rect", { x, y: 100 - review - high, width: width * 0.76, height: high, class: "column high" }),
    );
  });
  return h(
    "div",
    { class: "daychart" },
    s("svg", { viewBox: "0 0 100 100", class: "daychart-plot", preserveAspectRatio: "none", role: "img", "aria-label": "Alerts a day" }, columns),
    h(
      "div",
      { class: "daychart-axis" },
      h("span", null, dayLabel(days[0].day)),
      h("span", null, `most in a day: ${count(most)}`),
      h("span", null, dayLabel(days[days.length - 1].day)),
    ),
    h("div", { class: "legend" }, h("span", { class: "key high" }, "High"), h("span", { class: "key review" }, "Review")),
  );
}

/**
 * A named group of numbers. Example: group("Cases", [{label: "Open", value: "4,300"}]).
 *
 * 名前のついた、数字のまとまり。
 */
function group(title, items) {
  return h("section", { class: `tile-group n${items.length}` }, h("div", { class: "group-title" }, title), tiles(items));
}

/**
 * The Overview screen. / Overview の画面。
 */
export async function render(main, me, rest, params = new URLSearchParams()) {
  const days = PERIODS.includes(Number(params.get("days"))) ? Number(params.get("days")) : 30;
  const found = await get(`/api/risk-overview?days=${days}`);
  const last = Date.parse(found.as_of.slice(0, 10));
  const first = last - (days - 1) * DAY;
  const { alerts, cases, disputes, release, model } = found;
  const positives = found.false_positives;

  fill(
    main,
    h("h2", null, "Overview"),
    h(
      "div",
      { class: "toolbar" },
      chips(PERIODS.map((period) => ({ label: `${period} days`, href: `#overview?days=${period}`, on: period === days }))),
      h(
        "span",
        { class: "states" },
        h("span", { class: `badge ${release.healthy ? "ok" : "bad"}` }, release.healthy ? "Release healthy" : "Release alerting more"),
        h("span", { class: `badge ${model.degraded ? "bad" : "ok"}` }, model.degraded ? "Model degrading" : "Model holding"),
      ),
      h("span", { class: "hint" }, `${dayLabel(new Date(first).toISOString().slice(0, 10))} to ${dayLabel(found.as_of.slice(0, 10))} ${found.as_of.slice(0, 4)}. Open cases and deadlines are as they stand now.`),
    ),
    h(
      "div",
      { class: "tile-groups" },
      group("Detection", [
        {
          label: "Alert precision",
          value: positives.rate === null ? rate(null) : rate(1 - positives.rate),
          note: "fraud among judged alerts",
          lead: true,
        },
        { label: "Alerts", value: count(alerts.total), note: `${count(alerts.high)} high, ${count(alerts.review)} review` },
        {
          label: "False positives",
          value: rate(positives.rate),
          note: "false alarms among judged",
          tone: positives.rate !== null && positives.rate >= 0.35 ? "bad" : positives.rate >= 0.2 ? "warn" : "",
        },
      ]),
      group("Cases", [
        { label: "Open", value: count(cases.open), href: "#cases", note: `${count(cases.unassigned)} unassigned` },
        { label: "Median age", value: cases.median_age_days === null ? "–" : `${cases.median_age_days} d`, note: "of open cases" },
      ]),
      disputes
        ? group("Disputes", [
            { label: "Win rate", value: rate(disputes.win_rate), note: "of decided disputes" },
            { label: "Overdue", value: count(disputes.overdue), tone: disputes.overdue ? "bad" : "", href: "#disputes?bucket=overdue", note: "past the deadline" },
            { label: "Due in 48 h", value: count(disputes.due_soon), tone: disputes.due_soon ? "warn" : "", href: "#disputes?bucket=due_soon", note: "respond first" },
          ])
        : null,
    ),
    h(
      "div",
      { class: "columns" },
      section(
        "Alerts a day",
        alerts.total ? dayColumns(alerts.by_day, first, last) : h("p", { class: "hint" }, "No alert in this period."),
        facts([
          ["High band", count(alerts.high)],
          ["Review band", count(alerts.review)],
        ]),
      ),
      section(
        "Why alerts were raised",
        h("p", { class: "hint" }, "The reasons named on the alerts of the period; an alert can name several."),
        bars(
          alerts.by_reason.map((row) => ({ name: reason(row.code), value: row.alerts })),
          true,
        ),
      ),
    ),
    h(
      "div",
      { class: "columns" },
      section(
        "Were the alerts right?",
        h("p", { class: "hint" }, "Counted in alerts, and an alert is raised for one transaction. The outcome, fraud or false alarm, is given to a case, so every alert of a case counts with the outcome of its case. Alert precision is the share of judged alerts that were fraud; the false positive rate is the rest, the share that were false alarms."),
        bars([
          { name: "Alerts closed as fraud", value: positives.fraud_alerts, tone: "bad", note: inCases(cases.closed.fraud) },
          { name: "Alerts closed as false alarm", value: positives.false_alarms, note: inCases(cases.closed.false_alarm) },
        ]),
        facts([
          ["Judged alerts (transactions)", count(positives.closed_alerts)],
          ["Precision", ofAlerts(positives.rate === null ? null : 1 - positives.rate, positives.fraud_alerts)],
          ["False positive rate", ofAlerts(positives.rate, positives.false_alarms)],
          ["Median time to close", cases.median_hours_to_close === null ? "–" : `${cases.median_hours_to_close} h after the last alert`],
        ]),
      ),
      section(
        "Open cases by age",
        bars(cases.by_age.map((row, index) => ({ name: row.age, value: row.cases, tone: index === cases.by_age.length - 1 ? "warn" : "" }))),
        facts([
          ["Open", count(cases.open)],
          ["Nobody assigned", count(cases.unassigned)],
        ]),
      ),
    ),
    h(
      "div",
      { class: "columns" },
      disputes
        ? section(
            "Disputes",
            bars([
              { name: "Won", value: disputes.won },
              { name: "Lost", value: disputes.lost, tone: "bad" },
            ]),
            facts([
              ["Win rate of the decided ones", rate(disputes.win_rate)],
              ["Open, past the deadline", count(disputes.overdue)],
              ["Open, due within 48 hours", count(disputes.due_soon)],
              ["Open, due later", count(disputes.later)],
            ]),
          )
        : null,
      section(
        "The release that scores now",
        h("p", { class: release.healthy ? "ok" : "error", role: "status" }, release.healthy ? "Healthy" : "Raising alerts far more often than the release before"),
        h("p", { class: "hint" }, `${release.reason[0].toUpperCase()}${release.reason.slice(1)}.`),
        facts([
          ["Model", release.model_version || "–"],
          ["Rules", release.rules_version || "–"],
        ]),
      ),
    ),
    section(
      "Is the model still as good as when it was released?",
      h("p", { class: model.degraded ? "error" : "ok", role: "status" }, model.degraded ? "Degrading: time to look at retraining" : "Holding"),
      model.reasons.map((sentence) => h("p", { class: "hint" }, `${sentence[0].toUpperCase()}${sentence.slice(1)}.`)),
      h(
        "p",
        { class: "hint" },
        `Precision comes from the outcome cases are closed with, recall from fraud that a chargeback confirmed. Floors: precision ${rate(model.limits.precision_floor)}, recall ${rate(model.limits.recall_floor)}. A week counts once ${count(model.limits.judged_alerts_a_week)} of its alerts are judged.`,
      ),
      facts([
        ["Precision, the two newest judged weeks", model.precision.newest_weeks.map(rate).join(" and ") || "–"],
        ["Recall on confirmed fraud", `${rate(model.recall.value)} of ${count(model.recall.confirmed_fraud)}`],
        ["Spread of scores against the first weeks", model.score_shift.highest_index === null ? "–" : `index ${model.score_shift.highest_index} at most (moved above ${model.limits.score_shift})`],
      ]),
      table(
        [
          { title: "Week of", cell: (row) => dayLabel(row.week) },
          { title: "Alerts", class: "number", cell: (row) => count(row.alerts) },
          { title: "Judged", class: "number", cell: (row) => count(row.judged_alerts) },
          { title: "Precision", class: "number strong", cell: (row) => (row.judged_alerts >= model.limits.judged_alerts_a_week ? rate(row.precision) : "–") },
          { title: "Fraud confirmed by chargeback", class: "number", cell: (row) => count(row.confirmed_fraud) },
          { title: "Recall", class: "number strong", cell: (row) => rate(row.recall) },
        ],
        model.weeks,
        "Nothing has been scored yet.",
      ),
    ),
  );
}
