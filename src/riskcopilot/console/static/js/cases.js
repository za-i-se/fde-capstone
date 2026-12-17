/**
 * Cases: the list of open cases, sorted and filtered as the person chooses, and one case with
 * its alerts, history, notes and the customer's contact tokens (which a person who is entitled
 * can unmask for five minutes). The person a case is assigned to closes it as fraud or as a
 * false alarm; closed cases have a list of their own.
 *
 * ケース: 開いているケースの一覧（並べ方と絞り込みは、本人が選ぶ）。ケース1件には、アラート、履歴、調査メモ、
 * 顧客の連絡先のトークン（権限のある人は、5 分だけマスクを解除できる）。担当者は、ケースを fraud か
 * false alarm として閉じる。閉じたケースは、別の一覧で見られる。
 */

import { get, post, sendFile } from "./api.js";
import * as chat from "./chat.js";
import { busy, chips, facts, fill, h, lead, message, moment, pager, raw, scoreBar, section, sortTitle, table, tiles } from "./dom.js";
import { count, eventText, money, percent, score, shortWhen, when, words } from "./format.js";
import { PAGE_SIZE, address, apiQuery, pageOf, rangeText, sortChange } from "./listing.js";
import { reason, reasonList } from "./reference.js";
import { tokenChip } from "./unmask.js";

const FILTERS = ["mine", "in_ring", "unassigned", "high", "closed"];

/**
 * The tone of a score: "bad" for the high band, "warn" below it. Example: 0.95 -> "bad".
 *
 * スコアの色合い: high の帯なら "bad"、それより下は "warn"。
 */
function tone(value) {
  return Number(value) >= 0.9 ? "bad" : "warn";
}

/**
 * A score with the band it falls in, as text. A case exists only from the review threshold on.
 * Example: 1 -> "1.000 · High"; 0.15 -> "0.150 · Review".
 *
 * スコアと、その band を、文字で。ケースがあるのは、review のしきい値から上だけ。
 */
export function scoreWithBand(value) {
  return `${score(value)} · ${Number(value) >= 0.9 ? "High" : "Review"}`;
}

/**
 * The words on the button that closes a case as fraud, by how many of its alerts are set apart as not fraud.
 * Example: (5, 0) -> "Yes, close as fraud"; (5, 2) -> "Yes, close: 3 fraud, 2 not fraud".
 *
 * ケースを不正として閉じるボタンの文字。不正ではないとして分けた alert の件数で変わる。
 */
export function closeAsFraudLabel(alerts, apart) {
  return apart ? `Yes, close: ${count(alerts - apart)} fraud, ${count(apart)} not fraud` : "Yes, close as fraud";
}

/**
 * What the page says once a case is closed. Example: ("fraud", 2) -> "The case is closed as fraud; 2 of its payments as not fraud."
 *
 * ケースを閉じたあとに、ページが言うこと。
 */
export function closedText(outcome, apart = 0) {
  if (outcome !== "fraud") return "The case is closed as a false alarm.";
  return apart ? `The case is closed as fraud; ${count(apart)} of its payments as not fraud.` : "The case is closed as fraud.";
}

/**
 * How one alert of a closed case was judged, as a badge: its own outcome, or its case's when the
 * case was closed before alerts had one. Example: ({outcome: "false_alarm"}, {outcome: "fraud"}) -> "Not fraud".
 *
 * 閉じたケースの alert 1件がどう判定されたかを、バッジで示す: alert 自身の outcome。alert が outcome を
 * 持つ前に閉じたケースなら、ケースの outcome。
 */
export function judged(alert, found) {
  const outcome = alert.outcome || found.outcome;
  if (!outcome) return null;
  return outcome === "fraud" ? ["badge bad", "Fraud"] : ["badge ok", "Not fraud"];
}

/**
 * What is asked before a case is closed as fraud: its alerts, each ticked as fraud. A payment
 * that was not fraud is unticked, and gets its own outcome (migration 0030). At least one alert
 * stays fraud; a case with none is closed as a false alarm.
 *
 * ケースを不正として閉じる前に聞くこと: ケースの alert。それぞれに「不正」のチェックが入っている。
 * 不正ではなかった支払いは、チェックを外す。その alert は、自分の outcome を持つ（migration 0030）。
 * 少なくとも1件は、不正のまま残す。1件も残らないケースは、誤検知として閉じる。
 */
function fraudQuestion(found, status, done) {
  const apart = new Set();
  const yes = h(
    "button",
    {
      type: "button",
      class: "primary",
      onclick: async () => {
        const closed = await busy(yes, status, () => post(`/api/cases/${found.case_id}/close`, { outcome: "fraud", not_fraud: [...apart] }));
        if (closed) done(closedText("fraud", apart.size));
      },
    },
    closeAsFraudLabel(found.alerts, 0),
  );
  const none = h("p", { class: "hint", role: "status" });
  /**
   * The tick of one alert: unticked, its payment is set apart, and the button counts again.
   *
   * alert 1件のチェック。外すと、その支払いを分け、ボタンの件数を数え直す。
   */
  const tick = (row) =>
    h(
      "label",
      { class: "check" },
      h("input", {
        type: "checkbox",
        checked: true,
        onchange: (event) => {
          if (event.target.checked) apart.delete(row.txn_id);
          else apart.add(row.txn_id);
          fill(yes, closeAsFraudLabel(found.alerts, apart.size));
          yes.disabled = apart.size >= found.alerts;
          fill(none, yes.disabled ? "No payment is left as fraud: close the case as a false alarm." : null);
        },
      }),
      "Fraud",
    );
  return section(
    "Which payments were fraud?",
    h("p", { class: "hint" }, "Untick a payment that was not fraud. A closed case cannot be opened again."),
    table(
      [
        { title: "Fraud?", cell: tick },
        { title: "Transaction", cell: (row) => h("code", null, row.txn_id) },
        { title: "Amount", class: "number", cell: (row) => money(row.amount, row.currency) },
        { title: "Merchant", cell: (row) => h("code", null, row.merchant_id) },
        { title: "Score", class: "number", cell: (row) => score(row.score) },
        { title: "Raised", cell: (row) => when(row.raised_at) },
      ],
      found.alert_list,
      "No alerts.",
    ),
    none,
    h("div", { class: "row" }, yes, h("button", { type: "button", onclick: () => fill(status) }, "Cancel")),
  );
}

/**
 * The two buttons that close a case, for the person it is assigned to. A closed case cannot be opened
 * again, so the first press only asks, in the message line of the page; the second one closes.
 * Closing as fraud asks which payments were fraud (`fraudQuestion`).
 *
 * ケースを閉じる2つのボタン。担当者にだけ出す。閉じたケースは開き直せないので、1回目に押したときは、
 * ページのメッセージの行で確かめるだけ。2回目で閉じる。不正として閉じるときは、どの支払いが不正だったかを
 * 聞く（`fraudQuestion`）。
 */
function closeButtons(found, me, status, done) {
  if (found.status !== "open" || found.assigned_to !== me.user_id || !me.permissions.includes("work_cases")) return [];
  return [
    ["fraud", "Close as fraud"],
    ["false_alarm", "Close as false alarm"],
  ].map(([outcome, label]) =>
    h(
      "button",
      {
        type: "button",
        onclick: () => {
          if (outcome === "fraud") {
            fill(status, fraudQuestion(found, status, done));
            return;
          }
          const yes = h(
            "button",
            {
              type: "button",
              class: "primary",
              onclick: async () => {
                const closed = await busy(yes, status, () => post(`/api/cases/${found.case_id}/close`, { outcome }));
                if (closed) done(closedText(outcome));
              },
            },
            `Yes, ${label.toLowerCase()}`,
          );
          const no = h("button", { type: "button", onclick: () => fill(status) }, "Cancel");
          fill(status, h("div", { class: "row", role: "alert" }, h("span", { class: "hint" }, "A closed case cannot be opened again."), yes, no));
        },
      },
      label,
    ),
  );
}

/**
 * How a closed case ended, as a badge: fraud in the colour of a problem, a false alarm in the calm one.
 *
 * 閉じたケースがどう終わったかを、バッジで示す: fraud は問題の色、false alarm は落ち着いた色。
 */
function outcomeBadge(found) {
  return found.outcome ? h("span", { class: `badge ${found.outcome === "fraud" ? "bad" : "ok"}` }, words(found.outcome)) : null;
}

/**
 * A badge from [class, words], or nothing. / [クラス, 言葉] からバッジを作る。なければ、何も作らない。
 */
function mark(look) {
  return look ? h("span", { class: look[0] }, look[1]) : null;
}

/**
 * The short view of one case next to the list: why it is there, and the ways on from here.
 *
 * 一覧の横に出す、ケース1件の要点: なぜそこにあるのか、ここからどこへ進めるか。
 */
function summary(found, me, reload) {
  const status = h("div");
  const steps = [h("a", { class: "button primary", href: `#cases/${found.case_id}` }, "Open case")];
  if (found.status === "open" && me.permissions.includes("work_cases") && found.assigned_to !== me.user_id) {
    const take = h(
      "button",
      {
        type: "button",
        onclick: async () => {
          const taken = await busy(take, status, () => post(`/api/cases/${found.case_id}/assign`));
          if (taken) reload();
        },
      },
      "Take case",
    );
    steps.push(take);
  }
  if (chat.available()) {
    steps.push(h("button", { type: "button", onclick: () => chat.open(`case:${found.case_id}`) }, "Ask copilot"));
  }
  return h(
    "aside",
    { class: "panel", "aria-label": `Case ${found.case_id}` },
    h("h3", null, `Case ${found.case_id} `, outcomeBadge(found)),
    h("p", { class: "hint" }, h("code", null, found.customer_ref), found.assigned_to ? ` · assigned to ${found.assigned_to}` : " · unassigned"),
    scoreBar(percent(found.max_score), scoreWithBand(found.max_score), tone(found.max_score)),
    h("p", { class: "hint" }, "Highest score among the alerts"),
    facts([
      ["Alerts", found.alerts],
      ["Amount in alerts", money(found.alert_amount, "INR")],
      ["Ring", found.ring_id ? h("a", { href: `#rings/${found.ring_id}` }, found.ring_id) : "none"],
      ["Opened", when(found.opened_at)],
      ["Last alert", when(found.last_alert_at)],
      ...(found.closed_at ? [["Closed", `${when(found.closed_at)} by ${found.closed_by}`]] : []),
    ]),
    h("h5", null, "Why it is here"),
    reasonList(found.reasons),
    h("div", { class: "row" }, steps),
    status,
  );
}

/**
 * The list of open cases, or of the closed ones. Sorting, filters and the page come from the address.
 *
 * 開いているケースの一覧。または、閉じたケースの一覧。並べ方、絞り込み、ページは、アドレスから決まる。
 */
async function list(main, me, params) {
  const [cases, numbers] = await Promise.all([
    get(`/api/cases?${apiQuery(params, [...FILTERS, "sort", "order"])}`),
    get(`/api/cases/summary?${apiQuery(params, FILTERS, 0)}`),
  ]);
  const current = { sort: params.get("sort") || "score", order: params.get("order") || "desc" };
  const page = pageOf(params);

  /**
   * The title of a column that can be sorted by. / 並べ替えのできる列の見出し。
   */
  const sortable = (title, column) =>
    sortTitle(title, address("cases", params, sortChange(current, column)), current.sort === column ? current.order : null);

  /**
   * A filter as a link that switches it on or off. / 絞り込みを、入れたり切ったりするリンク。
   */
  const filter = (label, name) => ({ label, href: address("cases", params, { [name]: params.get(name) ? null : 1 }), on: Boolean(params.get(name)) });
  const none = !FILTERS.some((name) => params.get(name));
  const panel = h("div", { class: "split-side" });
  let rows = [];

  /**
   * Show one case in the panel next to the list and mark its row. / ケース1件を横の欄に出し、その行に印を付ける。
   */
  function select(found) {
    fill(panel, summary(found, me, () => list(main, me, params)));
    for (const row of rows) row.classList.toggle("selected", row.getAttribute("data-id") === String(found.case_id));
  }

  const listing = table(
    [
      {
        title: "Case",
        cell: (row) =>
          lead(
            h("a", { href: `#cases/${row.case_id}` }, `Case ${row.case_id}`),
            row.reasons.length ? reason(row.reasons[0]) : "",
            outcomeBadge(row),
            row.ring_id ? h("span", { class: "badge bad" }, "Ring") : null,
            row.assigned_to ? h("span", { class: "person" }, row.assigned_to) : null,
          ),
      },
      { title: sortable("Highest score", "score"), cell: (row) => scoreBar(percent(row.max_score), scoreWithBand(row.max_score), tone(row.max_score)) },
      { title: sortable("Alerts", "alerts"), class: "number", cell: (row) => row.alerts },
      { title: sortable("Amount in alerts", "amount"), class: "number strong", cell: (row) => money(row.alert_amount) },
      { title: sortable("Last alert", "last_alert"), cell: (row) => moment(shortWhen(row.last_alert_at), when(row.last_alert_at)) },
    ],
    cases,
    params.get("closed") ? "No closed case matches these filters." : "No open case matches these filters.",
    (row) => ({
      "data-id": row.case_id,
      tabindex: 0,
      onclick: () => select(row),
      onkeydown: (event) => {
        if (event.key === "Enter" && event.target === event.currentTarget) select(row);
      },
    }),
  );
  rows = [...listing.querySelectorAll("tbody tr")];
  fill(
    main,
    h("h2", null, "Cases"),
    h("p", { class: "hint" }, "Each transaction is scored on its own. One that reaches the review threshold raises an alert, and a case collects the alerts of one customer. The score shown for a case is the highest among its alerts."),
    tiles([
      { label: "Open", value: count(numbers.open), href: "#cases", on: none },
      { label: "High risk", value: count(numbers.high), tone: "bad", href: address("cases", params, { high: 1 }), on: Boolean(params.get("high")) },
      { label: "In a ring", value: count(numbers.in_ring), href: address("cases", params, { in_ring: 1 }), on: Boolean(params.get("in_ring")) },
      { label: "Unassigned", value: count(numbers.unassigned), href: address("cases", params, { unassigned: 1 }), on: Boolean(params.get("unassigned")) },
      { label: "Assigned to me", value: count(numbers.mine), href: address("cases", params, { mine: 1 }), on: Boolean(params.get("mine")) },
      { label: "Closed", value: count(numbers.closed), href: "#cases?closed=1&sort=closed", on: Boolean(params.get("closed")) },
    ]),
    h(
      "div",
      { class: "toolbar" },
      chips([{ label: "All", href: "#cases", on: none }, filter("High risk", "high"), filter("In a ring", "in_ring"), filter("Unassigned", "unassigned"), filter("Mine", "mine"), filter("Closed", "closed")]),
      h("span", { class: "hint" }, `${count(numbers.matching)} cases match. Select a column title to sort.`),
    ),
    h("div", { class: "split" }, h("div", { class: "split-main" }, listing), panel),
    pager(
      rangeText(page, PAGE_SIZE, numbers.matching),
      page > 1 ? address("cases", params, { page: page - 1 }) : null,
      page * PAGE_SIZE < numbers.matching ? address("cases", params, { page: page + 1 }) : null,
    ),
  );
  if (cases.length) select(cases[0]);
  else fill(panel);
}

/**
 * The investigation notes of a case and, for those who may write, the form for a new one.
 * A note with a name, a card number or contact data is refused by the server; its sentence is shown.
 *
 * ケースの調査メモと、書いてよい人には、新しいメモのフォーム。
 * 氏名・カード番号・連絡先を含むメモは、サーバーが断る。その文を見せる。
 */
function notes(found, me, reload) {
  if (found.notes === null) {
    return section("Investigation notes", h("p", { class: "hint" }, "Your role does not include investigation notes."));
  }
  const items = found.notes.map((note) =>
    h("li", null, h("p", null, raw(note.body)), h("p", { class: "hint" }, `${note.author}, ${when(note.created_at)}`)),
  );
  let form = null;
  if (me.permissions.includes("write_case_notes")) {
    const body = h("textarea", { required: true, maxlength: 4000, rows: 3, placeholder: "Refer to people by token or customer ID, never by name." });
    const save = h("button", { type: "submit" }, "Add note");
    const status = h("div");
    form = h(
      "form",
      {
        onsubmit: async (event) => {
          event.preventDefault();
          const saved = await busy(save, status, () => post(`/api/cases/${found.case_id}/notes`, { body: body.value }));
          if (saved) reload("Note added.");
        },
      },
      h("label", null, "New note", body),
      h("div", { class: "row" }, save),
      status,
    );
  }
  return section(
    `Investigation notes (${items.length})`,
    items.length ? h("ul", { class: "notes" }, items) : h("p", { class: "hint" }, "No notes yet."),
    form,
  );
}

const FILE_KINDS = ["bank_response", "merchant_correspondence", "screenshot", "other"];
const FILE_STATUS = { received: ["badge warn", "Received, being read"], added: ["badge ok", "Read"], rejected: ["badge bad", "Not accepted"] };
const MAX_FILE_BYTES = 5 * 1024 * 1024;
const LOOK_AGAIN_MS = 3000;

/**
 * The files attached to a case: each with how it was read and its protected text. The file itself
 * is never shown and is not kept; card numbers, names and contact details in it are tokens.
 * Those who may write notes get the form to attach one more.
 *
 * ケースに付けたファイル: それぞれ、どう読んだかと、保護した文章。ファイルそのものは見せないし、残っていない。
 * その中のカード番号・氏名・連絡先は、トークンになっている。メモを書ける人には、もう1つ付けるフォームを出す。
 */
function files(found, me, reload) {
  if (found.files === null) return null;
  const items = found.files.map((file) => {
    const [look, text] = FILE_STATUS[file.status] || ["badge", words(file.status)];
    return h(
      "details",
      { class: "customer-message" },
      h("summary", null, h("span", { class: look }, text), ` ${words(file.kind)} · ${file.format.toUpperCase()} · ${when(file.received_at)} · ${file.uploaded_by}`),
      file.body ? h("pre", null, file.body) : h("p", { class: "hint" }, file.detail || "The text appears here once the file is read."),
    );
  });
  let form = null;
  if (found.status === "open" && me.permissions.includes("write_case_notes")) {
    const kind = h("select", { "aria-label": "What the file is" }, FILE_KINDS.map((name) => h("option", { value: name }, words(name))));
    const chosen = h("input", { type: "file", required: true, accept: "application/pdf,image/png,image/jpeg", "aria-label": "File" });
    const send = h("button", { type: "submit" }, "Attach file");
    const status = h("div");
    form = h(
      "form",
      {
        class: "row",
        onsubmit: async (event) => {
          event.preventDefault();
          const picked = chosen.files[0];
          if (picked.size > MAX_FILE_BYTES) {
            fill(status, message("error", "The file is larger than 5 MB."));
            return;
          }
          const path = `/api/cases/${found.case_id}/files?kind=${encodeURIComponent(kind.value)}`;
          const taken = await busy(send, status, () => sendFile(path, picked));
          if (taken) reload("The file was received. It is being read now.");
        },
      },
      kind,
      chosen,
      send,
      status,
    );
  }
  return section(
    `Files (${items.length})`,
    h("p", { class: "hint" }, "Only the text of a file is kept, with card numbers, names and contact details replaced by tokens. The file itself is deleted once it is read."),
    items.length ? items : h("p", { class: "hint" }, "No file attached."),
    form,
  );
}

/**
 * What was sent to the dispute agent when the case was closed as fraud (A2A, ADR 0039): whether it
 * arrived, and how many disputes it told. Null when nothing was sent.
 *
 * ケースを不正として閉じたときに、dispute のエージェントへ送ったもの（A2A、ADR 0039）: 届いたかどうかと、
 * いくつの dispute に伝えたか。何も送っていなければ null。
 */
function a2aBlock(found) {
  if (!found.a2a || !found.a2a.length) return null;
  const LOOK = { completed: "badge ok", pending: "badge warn", failed: "badge bad" };
  return section(
    "Sent to the dispute agent",
    found.a2a.map((task) => {
      const told = task.result && task.result.disputes ? task.result.disputes.length : 0;
      return h(
        "p",
        null,
        h("span", { class: LOOK[task.status] || "badge" }, words(task.status)),
        " ",
        task.status === "completed" ? `${told} ${told === 1 ? "dispute" : "disputes"} told` : task.last_error || "",
        h("span", { class: "hint" }, ` · ${when(task.created_at)} · ${task.attempts} attempt(s)`),
      );
    }),
  );
}

/**
 * One case in full. / ケース1件の全体。
 */
async function detail(main, me, caseId, note = "") {
  const found = await get(`/api/cases/${encodeURIComponent(caseId)}`);
  // While an attached file is being read, look again in a few seconds, as long as the person is
  // still on this case.
  // 付けたファイルを読んでいるあいだは、数秒後にもう一度見る。その人が、まだこのケースを開いているかぎり。
  if ((found.files || []).some((file) => file.status === "received")) {
    const here = window.location.hash;
    window.setTimeout(() => {
      if (window.location.hash === here && main.isConnected) detail(main, me, caseId, note);
    }, LOOK_AGAIN_MS);
  }

  /**
   * Draw the case again with a message on top. / メッセージを上に付けて、ケースを描き直す。
   */
  const reload = (text) => detail(main, me, caseId, text);
  const status = h("div");
  const steps = [];
  if (found.status === "open" && me.permissions.includes("work_cases") && found.assigned_to !== me.user_id) {
    const take = h(
      "button",
      {
        type: "button",
        class: "primary",
        onclick: async () => {
          const taken = await busy(take, status, () => post(`/api/cases/${found.case_id}/assign`));
          if (taken) reload("The case is assigned to you.");
        },
      },
      "Take case",
    );
    steps.push(take);
  }
  steps.push(...closeButtons(found, me, status, reload));
  if (chat.available()) {
    steps.push(h("button", { type: "button", onclick: () => chat.open(`case:${found.case_id}`) }, "Ask copilot about this case"));
  }
  fill(
    main,
    h("p", { class: "crumb" }, h("a", { href: "#cases" }, "← Cases")),
    note ? message("ok", note) : null,
    h("div", { class: "title-row" }, h("h2", null, `Case ${found.case_id}`), h("span", { class: "badge" }, words(found.status)), outcomeBadge(found), h("div", { class: "row" }, steps)),
    status,
    h(
      "div",
      { class: "columns" },
      section(
        "Overview",
        scoreBar(percent(found.max_score), scoreWithBand(found.max_score), tone(found.max_score)),
        facts([
          ["Customer", h("code", null, found.customer_ref)],
          ["Alerts", found.alerts],
          ["Ring", found.ring_id ? h("a", { href: `#rings/${found.ring_id}` }, found.ring_id) : "none"],
          ["Assigned to", found.assigned_to || "nobody"],
          ["Opened", when(found.opened_at)],
          ["Last alert", when(found.last_alert_at)],
          ...(found.closed_at ? [["Closed", `${when(found.closed_at)} by ${found.closed_by}`]] : []),
        ]),
      ),
      section(
        "Customer contact (masked)",
        h("p", { class: "hint" }, "A clear value is shown for five minutes, to those the policy allows. Every request is in the audit log."),
        h("ul", { class: "tokens" }, found.contact_tokens.map((token) => h("li", null, tokenChip(token, found.case_id)))),
      ),
    ),
    section(
      `Alerts (${found.alert_list.length} shown)`,
      table(
        [
          { title: "Transaction", cell: (row) => h("code", null, row.txn_id) },
          { title: "Score", cell: (row) => scoreBar(percent(row.score), score(row.score), tone(row.score)) },
          { title: "Amount", class: "number", cell: (row) => money(row.amount, row.currency) },
          { title: "Merchant", cell: (row) => h("code", null, row.merchant_id) },
          { title: "Method", cell: (row) => (row.payment_method === "upi" ? "UPI" : words(row.payment_method)) },
          { title: "Why", cell: (row) => reasonList(row.reason_codes) },
          { title: "Raised", cell: (row) => when(row.raised_at) },
          ...(found.status === "closed" ? [{ title: "Judged", cell: (row) => mark(judged(row, found)) }] : []),
        ],
        found.alert_list,
        "No alerts.",
      ),
    ),
    h(
      "div",
      { class: "columns" },
      notes(found, me, reload),
      files(found, me, reload),
      a2aBlock(found),
      section(
        "Actions on this case",
        found.events.length
          ? h("ul", { class: "timeline" }, found.events.map((event) =>
              h("li", null, h("span", { class: "hint" }, when(event.created_at)), " ", eventText(event.summary), ` (${event.actor}) `,
                event.action_id ? h("a", { href: `#actions/${event.action_id}` }, "open") : null)))
          : h("p", { class: "hint" }, "No privileged action on this case."),
      ),
    ),
  );
}

/**
 * The cases screen. In: the element to draw into, the logged-in person, the rest of the
 * address, and the list state from the address.
 *
 * ケースの画面。入力: 描く先の要素、ログインしている人、アドレスの残りの部分、アドレスの中の一覧の状態。
 */
export function render(main, me, [caseId] = [], params = new URLSearchParams()) {
  return caseId ? detail(main, me, caseId) : list(main, me, params);
}
