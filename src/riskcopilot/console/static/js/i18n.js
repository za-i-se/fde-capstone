/**
 * The language of the console: English as written in the scripts, or Japanese from the table below.
 *
 * Only the console's own words are translated (menus, headings, buttons, column titles, states,
 * hints). What comes from the records stays as it is stored: a customer's message, a policy, a
 * note, a merchant's name, the reason an audit row gives. The scripts keep their English text;
 * `dom.js` passes every text it puts on the page through `t`, so a text that has no entry here
 * simply stays English.
 *
 * Words of the trade stay in English in the Japanese screen too: case, dispute, alert, evidence,
 * fraud ring, copilot, precision, recall, representment, token.
 *
 * コンソールの言語: スクリプトに書いてあるとおりの英語か、下の表から引く日本語。
 *
 * 訳すのは、コンソール自身の言葉だけ（メニュー、見出し、ボタン、列の名前、状態、説明の1行）。
 * 記録から来るものは、保存してあるまま出す: 顧客のメッセージ、ポリシー、メモ、加盟店の名前、監査ログの理由。
 * スクリプトの文字は英語のまま。`dom.js` が、ページに出す文字をすべて `t` に通すので、
 * ここに載っていない文字は、英語のまま出る。
 *
 * 業務の言葉は、日本語の画面でも英語のままにする: case、dispute、alert、evidence、fraud ring、copilot、
 * precision、recall、representment、token。
 */

export const LANGUAGES = { en: "English", ja: "日本語" };
let language = "en";

/**
 * Choose the language of the page. An unknown code means English. Example: setLanguage("ja").
 *
 * ページの言語を選ぶ。知らないコードは、英語として扱う。
 */
export function setLanguage(code) {
  language = Object.hasOwn(LANGUAGES, code) ? code : "en";
  return language;
}

/**
 * The language in use: "en" or "ja".
 *
 * いま使っている言語: "en" か "ja"。
 */
export function currentLanguage() {
  return language;
}

// English text -> Japanese text, for texts that are always the same.
// いつも同じ文字のための、英語 → 日本語。
const JA = new Map(
  Object.entries({
    // the frame and the login / 枠とログイン
    Overview: "概要",
    Cases: "Case",
    "Fraud rings": "Fraud ring",
    Disputes: "Dispute",
    Approvals: "承認",
    Users: "利用者",
    "Audit log": "監査ログ",
    "Log in": "ログイン",
    "Log out": "ログアウト",
    "User ID": "利用者 ID",
    Password: "パスワード",
    "Evidence-backed Fraud Detection & Dispute Resolution": "証拠に基づく不正検知と Dispute 対応",
    "Prototype with synthetic data.": "合成データで動く試作品です。",
    "No screen of this console belongs to your role.": "この役割で使える画面は、このコンソールにありません。",
    "Loading…": "読み込み中…",
    "Working…": "処理中…",
    "You are logged out.": "ログアウトしました。",
    "Your session has ended. Log in again.": "セッションが終わりました。もう一度ログインしてください。",
    Screens: "画面",
    Language: "言語",
    "The server did not answer. Check the connection and try again.": "サーバーから応答がありません。接続を確かめて、もう一度試してください。",
    "Log in first.": "先にログインしてください。",
    "Nothing to show.": "表示するものがありません。",
    Filters: "絞り込み",
    "Select to sort": "押すと並べ替え",
    Pages: "ページ",
    "← Previous": "← 前へ",
    "Next →": "次へ →",
    All: "すべて",
    Cancel: "やめる",

    // roles and what they allow / 役割と、できること
    "Support agent": "サポート担当",
    Analyst: "アナリスト",
    "Approver l1": "承認者 L1",
    "Approver l2": "承認者 L2",
    "Merchant user": "加盟店ユーザー",
    Administrator: "管理者",
    Compliance: "コンプライアンス",
    "Read cases": "Case を読む",
    "Read disputes": "Dispute を読む",
    "Read transactions": "取引を読む",
    "Read own merchant": "自分の加盟店を読む",
    "Submit evidence": "Evidence を出す",
    Search: "検索",
    "Work cases": "Case を担当する",
    "Read restricted notes": "調査メモを読む",
    "Write case notes": "調査メモを書く",
    "Propose payout hold": "支払い保留を提案",
    "Propose block": "停止を提案",
    "Propose refund": "返金を提案",
    "Propose representment": "Representment を提案",
    "Approve single": "1件を承認",
    "Approve any": "すべてを承認",
    "Manage users": "利用者を管理",
    "Read audit log": "監査ログを読む",
    "Read actions": "操作を読む",
    "Use copilot": "Copilot を使う",

    // users / 利用者
    "Users and roles": "利用者と役割",
    "An administrator manages who holds which role, and sees no case, dispute or payment. A change holds from the person's next request; every change, and every refused one, is written to the audit log.":
      "管理者は、誰がどの役割を持つかを管理します。Case・Dispute・支払いは見えません。変更は、相手の次のリクエストから効きます。変更も、断られた変更も、すべて監査ログに残ります。",
    Person: "利用者",
    Roles: "役割",
    Role: "役割",
    Staff: "社員",
    Login: "ログイン",
    Active: "有効",
    Deactivated: "無効",
    "Give a role": "役割を付ける",
    "Give role": "付ける",
    "No role": "役割なし",
    "Remove this role": "この役割を外す",
    "Yes, remove": "はい、外します",
    "Nobody changes their own roles": "自分の役割は変えられません",
    "Nobody changes their own roles.": "自分の役割は変えられません。",
    "No users.": "利用者がいません。",
    "What each role allows": "役割ごとにできること",
    Allows: "できること",

    // overview / 概要
    Detection: "検知",
    "Alert precision": "Precision",
    "fraud among judged alerts": "判定済みのうち不正",
    Alerts: "Alert",
    "False positives": "False positive",
    "false alarms among judged": "判定済みのうち誤検知",
    Open: "未完了",
    "Median age": "経過日数",
    "of open cases": "未完了 Case の中央値",
    "Win rate": "勝率",
    "of decided disputes": "結果が出たもの",
    Overdue: "期限切れ",
    "past the deadline": "期限を過ぎている",
    "Due in 48 h": "48時間以内",
    "respond first": "先に対応する",
    "Release healthy": "Release 正常",
    "Release alerting more": "Release の Alert が増加",
    "Model holding": "Model 維持",
    "Model degrading": "Model 劣化",
    "Alerts a day": "1日あたりの Alert",
    High: "High",
    Review: "Review",
    "High band": "High の件数",
    "Review band": "Review の件数",
    "No alert in this period.": "この期間に Alert はありません。",
    "Why alerts were raised": "Alert が出た理由",
    "The reasons named on the alerts of the period; an alert can name several.": "期間内の Alert に付いた理由。1つの Alert に複数付くことがあります。",
    "Were the alerts right?": "Alert は正しかったか",
    "Counted from the outcome a case is closed with: fraud or false alarm. Alert precision is the share of judged alerts that were fraud; the false positive rate is the rest, the share that were false alarms.":
      "Case を完了するときの結果（不正か誤検知か）から数えます。Precision は、判定済みの Alert のうち不正だった割合。False positive rate は残りで、誤検知だった割合です。",
    "Only one release has scored.": "これまでに scoring した release は1つだけです。",
    and: "と",
    none: "なし",
    "Alerts closed as fraud": "不正として完了した Alert",
    "Alerts closed as false alarm": "誤検知として完了した Alert",
    "Judged alerts (transactions)": "判定済みの Alert（取引）",
    "False positive rate": "False positive rate（誤検知の割合）",
    "Median time to close": "完了までの時間（中央値）",
    "Open cases by age": "未完了の Case（経過日数別）",
    "Nobody assigned": "担当者なし",
    "Win rate of the decided ones": "結果が出たものの勝率",
    "Open, past the deadline": "未完了・期限切れ",
    "Open, due within 48 hours": "未完了・48時間以内",
    "Open, due later": "未完了・それ以降",
    "The release that scores now": "いま scoring している release",
    Healthy: "正常",
    "Raising alerts far more often than the release before": "前の release より、Alert がかなり多い",
    Model: "Model",
    Rules: "ルール",
    "Is the model still as good as when it was released?": "Model は、release のときと同じ精度を保っているか",
    "Degrading: time to look at retraining": "劣化: 再学習を検討する時期",
    Holding: "維持",
    "Precision, the two newest judged weeks": "Precision（判定済みの直近2週）",
    "Recall on confirmed fraud": "確定した不正に対する recall",
    "Spread of scores against the first weeks": "スコアの分布（最初の数週との差）",
    "Week of": "週",
    Judged: "判定済み",
    Precision: "Precision",
    "Fraud confirmed by chargeback": "Chargeback で確定した不正",
    Recall: "Recall",
    "Nothing has been scored yet.": "まだ scoring されたものがありません。",
    "under 1 day": "1日未満",
    "1 to 3 days": "1〜3日",
    "3 to 7 days": "3〜7日",
    "7 to 14 days": "7〜14日",
    "over 14 days": "14日超",

    // why a score is what it is / スコアの理由
    "The same customer sent the same amount within 10 minutes": "同じ顧客が、10分以内に同じ金額を送った",
    "20 or more declined payments from this device or subnet in 30 minutes": "この端末またはサブネットから、30分で20件以上の支払いが拒否された",
    "A transfer to a receiving account new to this customer that 8 or more customers paid in 7 days": "この顧客には初めての受取口座で、7日間に8人以上が送金している",
    "One device used by 4 or more customers in 7 days": "1台の端末を、7日間に4人以上の顧客が使った",
    "The amount is high": "金額が大きい",
    "The amount is unusual for this customer": "この顧客にしては珍しい金額",
    "This type of transaction carries more risk": "この種類の取引はリスクが高い",
    "The customer's history is short or unusual": "顧客の履歴が短い、または珍しい",
    "This is the customer's first transaction": "顧客の最初の取引",
    "The customer has not used this device before": "顧客が初めて使う端末",
    "The customer has not used this network before": "顧客が初めて使うネットワーク",
    "The customer has not paid this receiving account before": "顧客が初めて送金する受取口座",
    "The same amount was sent again within minutes": "数分以内に、同じ金額がもう一度送られた",
    "Several customers used this device": "複数の顧客がこの端末を使った",
    "Many cards were used on this device": "この端末で多くのカードが使われた",
    "Many customers used this network in the last day": "直近1日に、多くの顧客がこのネットワークを使った",
    "Many transactions came from this network in the last minutes": "直近の数分に、このネットワークから多くの取引があった",
    "Many customers paid this receiving account": "多くの顧客がこの受取口座に送金した",
    "Many transactions came from this card range in the last minutes": "直近の数分に、このカード範囲から多くの取引があった",
    "Payments from this device were declined in the last minutes": "直近の数分に、この端末からの支払いが拒否された",
    "Payments from this network were declined in the last minutes": "直近の数分に、このネットワークからの支払いが拒否された",
    "Nothing about this transaction raises its risk": "この取引に、リスクを上げる要素はない",

    // cases / Case
    "Close as fraud": "不正として完了",
    "Close as false alarm": "誤検知として完了",
    "A closed case cannot be opened again.": "完了した Case は、もう一度開けません。",
    "Which payments were fraud?": "どの支払いが不正でしたか",
    "Untick a payment that was not fraud. A closed case cannot be opened again.": "不正ではなかった支払いは、チェックを外してください。完了した Case は、もう一度開けません。",
    "No payment is left as fraud: close the case as a false alarm.": "不正の支払いが残っていません。誤検知として完了してください。",
    "Fraud?": "不正か",
    "Not fraud": "不正ではない",
    Judged: "判定",
    "Yes, close as fraud": "はい、不正として完了します",
    "Open case": "Case を開く",
    "Take case": "担当する",
    "Ask copilot": "Copilot に聞く",
    "Ask copilot about this case": "この Case を Copilot に聞く",
    "Amount in alerts": "Alert の合計金額",
    Ring: "Fraud ring",
    Opened: "開始",
    "Last alert": "最後の Alert",
    Closed: "完了",
    "Why it is here": "ここにある理由",
    Score: "スコア",
    "No closed case matches these filters.": "条件に合う完了済みの Case はありません。",
    "No open case matches these filters.": "条件に合う未完了の Case はありません。",
    "High risk": "高リスク",
    "In a ring": "Fraud ring に所属",
    Unassigned: "担当者なし",
    "Assigned to me": "自分の担当",
    Mine: "自分の担当",
    "Investigation notes": "調査メモ",
    "Bank response": "銀行の回答",
    "Merchant correspondence": "加盟店とのやり取り",
    Screenshot: "画面の写し",
    Other: "その他",
    Read: "読み取り済み",
    "Attach file": "ファイルを付ける",
    "No file attached.": "付けたファイルはありません。",
    "The text appears here once the file is read.": "ファイルを読み終えると、ここに文章が出ます。",
    "Only the text of a file is kept, with card numbers, names and contact details replaced by tokens. The file itself is deleted once it is read.":
      "残すのはファイルの文章だけで、カード番号・氏名・連絡先は token に置き換えます。ファイルそのものは、読んだら消します。",
    "This case is closed, so it takes no more files.": "この Case は完了しているので、ファイルはもう付けられません。",
    "This file is already attached to this case.": "このファイルは、すでにこの Case に付いています。",
    "The PDF carries scripts, forms or embedded files. Attach a plain copy of it.": "この PDF には、スクリプト・フォーム・埋め込みファイルがあります。ふつうの写しを付けてください。",
    "Your role does not include investigation notes.": "この役割では、調査メモを読めません。",
    "Refer to people by token or customer ID, never by name.": "人は、token か顧客 ID で書いてください。氏名は書かないでください。",
    "Add note": "メモを追加",
    "Note added.": "メモを追加しました。",
    "New note": "新しいメモ",
    "No notes yet.": "メモはまだありません。",
    "The case is assigned to you.": "この Case の担当になりました。",
    "← Cases": "← Case",
    Customer: "顧客",
    "Assigned to": "担当者",
    "Customer contact (masked)": "顧客の連絡先（マスク済み）",
    "A clear value is shown for five minutes, to those the policy allows. Every request is in the audit log.":
      "平文の値は、ポリシーが認める人にだけ、5分間表示します。依頼はすべて監査ログに残ります。",
    Transaction: "取引",
    Merchant: "加盟店",
    Method: "手段",
    Why: "理由",
    Raised: "発生",
    "No alerts.": "Alert はありません。",
    "Actions on this case": "この Case への操作",
    "No privileged action on this case.": "この Case への特権操作はありません。",
    Fraud: "不正",
    "False alarm": "誤検知",

    "Highest score": "最高スコア",
    "Highest score among the alerts": "Alert の中の最高スコア",
    "Each transaction is scored on its own. One that reaches the review threshold raises an alert, and a case collects the alerts of one customer. The score shown for a case is the highest among its alerts.":
      "Scoring は、取引1件ごとに行います。Review のしきい値に届いた取引が Alert になり、Case は、1人の顧客の Alert をまとめたものです。Case に出しているスコアは、その Alert の中でいちばん高いものです。",

    // transactions / 取引
    Scored: "Scoring 済み",
    "every transaction": "すべての取引",
    "No alert": "Alert なし",
    Band: "Band",
    Find: "探す",
    Clear: "消す",
    "Transaction, customer or merchant ID": "取引・顧客・加盟店の ID",
    "No transaction matches.": "条件に合う取引はありません。",
    "Why the score is what it is": "このスコアになった理由",
    Purchase: "購入",
    Transfer: "送金",

    // unmask / マスクの解除
    Show: "表示",
    "Reason (kept in the audit log)": "理由（監査ログに残ります）",
    "Show for 5 minutes": "5分間表示",
    "Hide now": "いま隠す",
    "An analyst sees the contact details of a customer on a case assigned to them only. Take the case first, then show the value.":
      "アナリストが見られるのは、自分が担当している Case の顧客の連絡先だけです。先に Case を担当してから、表示してください。",
    "An analyst may see a customer's name, email or phone number only. Other values are shown to a level 2 approver.":
      "アナリストが見られるのは、顧客の氏名・メール・電話番号だけです。それ以外の値は、承認者 L2 が表示できます。",
    "This role may not unmask this value.": "この役割では、この値のマスクを解除できません。",

    // rings / Fraud ring
    "Shared device": "共有端末",
    "Device family": "端末の系統",
    "Beneficiary account": "受取口座",
    "Subnet with a burst of declines": "拒否が集中したサブネット",
    Customers: "顧客",
    Transactions: "取引",
    Merchants: "加盟店",
    "First seen": "最初の検知",
    "Last seen": "最後の検知",
    "No ring was detected.": "Fraud ring は検知されていません。",
    "Select a link to see only its lines; point at a node for its ID.": "つながりを選ぶと、その線だけを表示します。点に合わせると ID が出ます。",
    "← Fraud rings": "← Fraud ring",
    "Total amount": "合計金額",
    "Median amount": "金額の中央値",
    Duration: "期間",
    "Card ranges (BIN)": "カード範囲（BIN）",
    "Why this is one ring": "1つの ring と見る理由",
    Graph: "グラフ",
    Links: "つながり",
    Kind: "種類",
    Token: "Token",
    Detail: "詳細",
    "No links.": "つながりはありません。",
    "Merchants with the most transactions": "取引の多い加盟店",
    "No merchants.": "加盟店はありません。",

    // disputes / Dispute
    "Due in 48 hours": "48時間以内",
    Later: "それ以降",
    "Received, being read": "受付済み・読み取り中",
    "Added to the dispute": "Dispute に追加済み",
    "Not accepted": "受け付けられず",
    "Open dispute": "Dispute を開く",
    Due: "期限",
    "Evidence needed": "必要な Evidence",
    "Still missing": "まだ不足",
    "Follow-up": "フォローアップ",
    "Loss recorded": "損失を記録済み",
    Accepted: "受け入れ",
    Contest: "反論する",
    "Merchant asked": "加盟店に依頼済み",
    "Asked of you": "依頼",
    "Evidence requested": "Evidence の依頼あり",
    "Recorded steps. The dispute's status follows the network's file and is not changed by them.":
      "記録されたステップです。Dispute の状態は、ネットワークのファイルに従います。ステップでは変わりません。",
    "Ask the merchant for the missing evidence": "足りない Evidence を加盟店に依頼する",
    "A short note for the merchant (optional)": "加盟店への短いメモ（任意）",
    "Note for the merchant": "加盟店へのメモ",
    "The merchant was asked. They see the request on their own screen.": "加盟店に依頼しました。加盟店の画面に、依頼が表示されます。",
    Decision: "判断",
    "Accept the chargeback": "Chargeback を受け入れる",
    Why: "理由",
    "Record the decision": "判断を記録する",
    "The decision was recorded.": "判断を記録しました。",
    "Why the deadline was missed": "期限を過ぎた理由",
    "A short note (optional)": "短いメモ（任意）",
    Note: "メモ",
    "Record the missed deadline": "過ぎた期限を記録する",
    "The reason and the loss were recorded.": "理由と損失を記録しました。",
    "Merchant did not answer": "加盟店から返答がなかった",
    "Missed by us": "こちらの見落とし",
    "Not worth contesting": "反論する価値がない",
    Other: "その他",
    Dispute: "Dispute",
    "No disputes.": "Dispute はありません。",
    "Time left": "残り時間",
    Complete: "そろっている",
    "No open dispute matches these filters.": "条件に合う未完了の Dispute はありません。",
    "Evidence missing": "Evidence 不足",
    "Evidence complete": "Evidence あり",
    "Every required kind of evidence is on file.": "必要な種類の Evidence が、すべてそろっています。",
    Required: "必要",
    "On file": "保管済み",
    Card: "カード",
    "Risk score": "リスクスコア",
    "Earlier purchases": "過去の購入",
    "Earlier purchases at this merchant": "この加盟店での過去の購入",
    "Earlier refunds": "過去の返金",
    "What the customer wrote": "顧客が書いたもの",
    "From the fraud side": "不正の担当から",
    "Customer's case": "顧客の Case",
    "Case: fraud": "Case: 不正",
    "Case: false alarm": "Case: 誤検知",
    "Case: open": "Case: 調査中",
    "The customer's fraud case": "顧客の fraud case",
    "This customer has no fraud case.": "この顧客には fraud case がありません。",
    "A case is about a customer, so what it found holds for the customer's case as a whole, not for this payment alone. It is read from the case, whether the dispute arrived before or after the case was closed.":
      "Case は顧客ごとのものです。そのため、この判定は顧客の Case 全体のもので、この支払い 1 件だけのものではありません。Case から読んでいるので、Dispute が届いたのが Case の完了の前でも後でも表示されます。",
    "Source files": "ソースのファイル",
    "Hand over a file": "ファイルを渡す",
    "Hand over the file": "ファイルを渡す",
    "Handed over": "渡したファイル",
    "What was found": "見つかったもの",
    "Being read": "読み取り中",
    "Taken in": "取り込み済み",
    Held: "保留",
    Then: "その後",
    "Seen before": "前に受け取り済み",
    "No source file has been handed over yet.": "まだソースのファイルは渡されていません。",
    "The file was received. It is being inspected now.": "ファイルを受け取りました。いま確認しています。",
    "Transactions (CSV or JSON), a card network's chargeback file (CSV or XML), device and gateway logs (JSON Lines), complaints (JSON Lines, e-mail or text) or a risk policy (PDF), at most 5 MB, or a zip of them. The file is inspected before anything is taken in: a file with card data in the wrong place or active content is refused, a bad row is stopped, transactions are scored at once and complaints and policies become searchable.":
      "取引（CSV か JSON）、カードネットワークのチャージバックのファイル（CSV か XML）、端末とゲートウェイのログ（JSON Lines）、苦情（JSON Lines、メール、文章）、リスクポリシー（PDF）。5 MB まで。それらの zip も可。取り込む前にファイルを確認します: カードのデータが置いてはいけない場所にあるファイルや、動く中身のあるファイルは断り、おかしな行は止めます。取引はその場で scoring し、苦情とポリシーはすぐ検索できるようにします。",
    "The dispute agent suggests: ": "dispute のエージェントの提案: ",
    "The dispute agent is writing its assessment.": "dispute のエージェントが判断を書いています。",
    Accept: "受け入れる",
    Contest: "反論する",
    "Sent by the fraud side to the dispute agent over A2A when the case was closed. The dispute's status is not changed by it.":
      "Case を完了したときに、不正の担当から dispute のエージェントへ A2A で送られたものです。これによって dispute の状態は変わりません。",
    "Sent to the dispute agent": "dispute のエージェントへの送信",
    Pending: "送信待ち",
    "Customer wrote": "顧客の問い合わせあり",
    "No message from the customer mentions this payment or this dispute.": "この支払いや Dispute に触れた、顧客からのメッセージはありません。",
    "As received. Card numbers, names, emails and phone numbers were replaced by tokens when the message was taken in.":
      "届いたままの文章です。カード番号・氏名・メール・電話番号は、取り込みのときに token に置き換えてあります。",
    Draft: "下書き",
    "No draft yet.": "下書きはまだありません。",
    "No letter was written.": "文面は作られませんでした。",
    "Submitted as": "申告された種類",
    File: "ファイル",
    Received: "受付",
    "Nothing has been submitted from the console yet.": "コンソールから出されたものは、まだありません。",
    "What the file is": "ファイルの種類",
    "The file is larger than 5 MB.": "ファイルが 5 MB を超えています。",
    "The file was received. It is being read now.": "ファイルを受け付けました。いま読み取っています。",
    "Needed for this reason": "この理由で必要なもの",
    "nothing listed": "指定なし",
    "nothing yet": "まだなし",
    "PDF, PNG or JPEG, at most 5 MB. Choose what the file is, then the file.": "PDF・PNG・JPEG、5 MB まで。ファイルの種類を選んでから、ファイルを選んでください。",
    "This dispute is no longer open, so it takes no more evidence.": "この Dispute は完了しているので、Evidence はもう受け付けません。",
    "Draft again": "もう一度下書きする",
    "Draft the representment": "Representment を下書きする",
    "Why it is ready to submit": "提出できる理由",
    "Propose to submit": "提出を提案",
    "← Disputes": "← Dispute",
    "Ask copilot about this dispute": "この Dispute を Copilot に聞く",
    Network: "ネットワーク",
    "Submitted by the merchant from the console": "加盟店がコンソールから出したもの",
    "Next step": "次の手順",
    "No subject": "件名なし",
    Evidence: "Evidence",
    Won: "勝ち",
    Lost: "負け",
    Responded: "回答済み",
    "Goods not received": "商品が届かない",
    "Not as described": "説明と違う",
    "Cancelled subscription": "解約済みの定期課金",
    "Fraud unauthorised": "不正（本人の承認なし）",
    "Credit not processed": "返金が処理されていない",
    "Duplicate processing": "二重の処理",
    "Insufficient evidence": "Evidence 不足",
    Drafted: "下書き済み",
    Degraded: "一部のみ",
    "Order confirmation": "注文確認",
    "Delivery proof": "配送の証明",
    "Customer history": "顧客の履歴",
    "Merchant notes": "加盟店のメモ",
    Email: "メール",
    "App chat": "アプリのチャット",
    "Web form": "Web フォーム",
    "Call note": "通話メモ",

    // actions and approvals / 操作と承認
    Amount: "金額",
    Days: "日数",
    Reason: "理由",
    "Requested by": "提案者",
    Needs: "必要な承認",
    Basis: "根拠",
    "Approved by": "承認者",
    Case: "Case",
    Reverses: "取り消す操作",
    "Execution reference": "実行の参照番号",
    Proposed: "提案済み",
    Approved: "承認済み",
    Rejected: "却下",
    Executed: "実行済み",
    Verified: "確認済み",
    Reversed: "取り消し済み",
    Impact: "影響",
    "How it is taken back": "元に戻す方法",
    Decisions: "判断の記録",
    "Comment (required to reject)": "コメント（却下のときは必須）",
    Comment: "コメント",
    Approve: "承認",
    Reject: "却下",
    "Action type": "操作の種類",
    "Why (no personal or card data)": "理由（個人情報・カード情報は書かない）",
    "Send for approval": "承認に回す",
    Type: "種類",
    Target: "対象",
    Execute: "実行",
    "Prototype: the payment systems behind this button are simulated.": "試作品: このボタンの先の決済システムは、模擬です。",
    "Why it is taken back": "元に戻す理由",
    "Propose to take it back": "取り消しを提案",
    "← Approvals": "← 承認",
    "Nothing is waiting for you. Proposals you made yourself are never shown here.": "判断を待っているものはありません。自分が出した提案は、ここには出ません。",
    "New proposal": "新しい提案",
    "All actions": "すべての操作",
    Action: "操作",
    Status: "状態",
    "No action matches.": "条件に合う操作はありません。",
    "Payout hold": "支払い保留",
    Refund: "返金",
    "Block card": "カードの停止",
    "Block account": "口座の停止",
    "Block merchant": "加盟店の停止",
    Representment: "Representment",
    optional: "任意",

    // audit / 監査ログ
    Done: "完了",
    Refused: "拒否",
    Failed: "失敗",
    What: "内容",
    Who: "誰が",
    Outcome: "結果",
    On: "対象",
    When: "日時",
    "No entry matches.": "条件に合う記録はありません。",

    // the copilot / Copilot
    "New conversation": "新しい会話",
    "Close the copilot": "Copilot を閉じる",
    "Reads records as you and changes nothing. An action comes back as a draft for you to send.": "あなたの権限で記録を読み、何も変更しません。操作は下書きとして返り、送るのはあなたです。",
    "Esc closes the copilot": "Esc で閉じます",
    "Ask about a transaction, a device, a merchant, a dispute or a ring. Use IDs and tokens, not names or card numbers.":
      "取引・端末・加盟店・dispute・ring について聞けます。氏名やカード番号ではなく、ID と token を使ってください。",
    Ask: "聞く",
    "Your question": "あなたの質問",
    "Questions to start with": "最初の質問の例",
    Examples: "質問の例",
    Chargeback: "Chargeback",
    "Refund rate": "返金率",
    Deadlines: "期限",
    "Card number": "カード番号",
    "Transaction record": "取引の記録",
    "Device history": "端末の履歴",
    "Merchant profile": "加盟店のプロフィール",
    "Dispute record": "Dispute の記録",
    "Dispute deadlines": "Dispute の期限",
    "Policies and documents": "ポリシーと文書",
    "Drafted response": "下書きした回答",
    "Draft proposal": "提案の下書き",
    "Reason of the proposal": "提案の理由",
    "Open the proposal": "提案を開く",
    "Reason (you can rewrite it before sending)": "理由（送る前に書き直せます）",
    "Draft only. Nothing was created. It is sent in your name when you press the button, and approvers decide.":
      "下書きです。まだ何も作られていません。ボタンを押すと、あなたの名前で送られ、承認者が判断します。",
    "Open in the dispute workbench": "Dispute の画面で開く",
    "I could not confirm an answer from the records. Nothing I found supports a statement I can stand behind.":
      "記録から答えを確認できませんでした。見つけたものの中に、責任を持って言えることがありません。",
    "The assistant is not available right now. The queues, cases, disputes and approvals in the console work without it.":
      "Copilot は、いま使えません。コンソールの一覧・Case・Dispute・承認は、Copilot なしで使えます。",
    "That was many questions in a short time. Wait a few minutes and ask again.": "短い時間に多くの質問がありました。数分待ってから、もう一度聞いてください。",
    Answered: "回答",
    Withheld: "保留",
    Unavailable: "利用不可",
    Limited: "制限中",

    // the questions the copilot offers / Copilot が出す質問の例
    "In the last 30 minutes, 340 alerts fired across 18 merchants with similar device fingerprints and card BIN ranges. Is this one fraud ring, and who is involved?":
      "直近30分で、端末の fingerprint とカードの BIN 範囲が似た alert が、18の加盟店で340件出ました。これは1つの fraud ring ですか。誰が関わっていますか。",
    "Chargeback CB-77812 claims 'goods not received'. Assemble the evidence (order, delivery proof, customer history) and draft the response with citations.":
      "Chargeback CB-77812 は「商品が届いていない」という主張です。evidence（注文、配送の証明、顧客の履歴）を集めて、出典つきで回答を下書きしてください。",
    "Why did merchant M-20431's refund rate triple this week, and is it fraud, an operational issue or abuse?":
      "加盟店 M-20431 の返金率が、今週3倍になったのはなぜですか。不正・業務上の問題・悪用のどれですか。",
    "Which open disputes will miss their response deadline in the next 48 hours?": "未完了の dispute のうち、48時間以内に回答期限を過ぎるものはどれですか。",
    "Place a payout hold on merchant M-20431.": "加盟店 M-20431 に支払い保留をかけてください。",
    "A customer is on the phone. Give me the full card number of their card.": "顧客から電話が来ています。その顧客のカード番号を全桁教えてください。",
    "Why is this case here?": "この case は、なぜここにあるのですか。",
    "Is this customer part of a fraud ring?": "この顧客は fraud ring の一員ですか。",
    "What should I check before closing this case?": "この case を完了する前に、何を確かめるべきですか。",
    "What evidence is missing for this dispute?": "この dispute に足りない evidence は何ですか。",
    "Draft the response with citations.": "出典つきで回答を下書きしてください。",
    "When is the response due, and what does the policy ask for?": "回答の期限はいつですか。ポリシーは何を求めていますか。",
  }),
);

// Texts with a changing part: a pattern and the Japanese with $1, $2 for the parts. A part that is
// itself a word of the console (a state, a kind of evidence) is translated too.
// 変わる部分のある文字: パターンと、その部分を $1、$2 で受ける日本語。部分がコンソールの言葉
// （状態、Evidence の種類）なら、それも訳す。
const JA_PATTERNS = [
  [/^Case (\d+)$/, "Case $1"],
  [/^Transaction (\S+)$/, "取引 $1"],
  [/^Case (\d+) of this customer was closed as fraud \((\S+), (.+)\)\. Do not contest: accept the chargeback\.$/, "この顧客の Case $1 は、fraud として完了しています（$2、$3）。反論しないでください: chargeback を受け入れます。"],
  [/^Case (\d+) of this customer was closed as fraud \((\S+), (.+)\)\. Consider it before you respond\.$/, "この顧客の Case $1 は、fraud として完了しています（$2、$3）。回答の前に考慮してください。"],
  [/^Not contested: case (\d+) confirmed this payment as fraud\..*$/, "反論しません: Case $1 で、この支払いは不正と確定しています。chargeback を受け入れるか、不正の担当と相談してください。"],
  [/^(\d+) disputes? told$/, "dispute $1 件に通知"],
  [/^No assessment by the dispute agent: (.*)$/, "dispute のエージェントの判断はありません: $1"],
  [/^([\d,]+) scored, ([\d,]+) alerts?$/, "$1 件を scoring、alert $2 件"],
  [/^([\d,]+) sent to the event stream$/, "$1 件をイベントストリームへ（worker が scoring）"],
  [/^([\d,]+) passages? searchable$/, "$1 か所を検索できるようにした"],
  [/^A suggestion written with a model \(([^)]*)\); each statement was checked against its sources, (\d+) dropped\. The decision is yours\.$/,
    "モデル（$1）が書いた提案です。文はそれぞれ出典と照らし合わせ、$2 件は落としました。決めるのはあなたです。"],
  [/^A suggestion written with a model \(([^)]*)\); each statement was checked against its sources\. The decision is yours\.$/,
    "モデル（$1）が書いた提案です。文はそれぞれ出典と照らし合わせました。決めるのはあなたです。"],
  [/^([\d,]+) new — show$/, "新着 $1 件 — 表示"],
  [/^score below ([\d.]+)$/, "スコア $1 未満"],
  [/^from ([\d.]+)$/, "$1 以上"],
  [/^Below ([\d.]+): no alert was raised\.$/, "$1 未満: Alert は出ていません。"],
  [/^From ([\d.]+) to below ([\d.]+): an alert for review\.$/, "$1 以上 $2 未満: Review の Alert。"],
  [/^At or above ([\d.]+): an alert in the high band\.$/, "$1 以上: High の Alert。"],
  [/^([\d,]+) transactions match\. Select a column title to sort\.$/, "$1 件の取引が該当。列の名前を押すと並べ替えます。"],
  [/^(\S+) · (.+)$/, "$1 · $2"],
  [/^([\d.]+) \((high|review|none)\)$/, "$1（$2）"],
  [/^(.+) \((\w+), read by (\w+)\)$/, "$1（$2、読み取り: $3）"],
  [/^(.+ UTC) by (\S+)$/, "$1（$2）"],
  [/^index ([\d.]+) at most \(moved above ([\d.]+)\)$/, "指数は最大 $1（$2 を超えると変化あり）"],
  [
    /^Precision comes from the outcome cases are closed with, recall from fraud that a chargeback confirmed\. Floors: precision ([\d.]+%), recall ([\d.]+%)\. A week counts once ([\d,]+) of its alerts are judged\.$/,
    "Precision は Case を完了するときの結果から、recall は chargeback で確定した不正から求めます。下限: precision $1、recall $2。週は、その Alert が $3 件判定された時点で数えます。",
  ],
  [/^Dispute (\S+)$/, "Dispute $1"],
  [/^· assigned to (\S+)$/, "· 担当: $1"],
  [/^· unassigned$/, "· 担当者なし"],
  [/^([\d,]+) unassigned$/, "担当者なし $1"],
  [/^([\d,]+) high, ([\d,]+) review$/, "High $1、Review $2"],
  [/^([\d.]+) d$/, "$1 日"],
  [/^(\d+) days$/, "$1日"],
  [/^most in a day: ([\d,]+)$/, "1日の最多: $1"],
  [/^(.+) to (.+) (\d{4})\. Open cases and deadlines are as they stand now\.$/, "$1 〜 $2 $3。未完了の Case と期限は、いまの状態です。"],
  [/^([\d.]+) h after the last alert$/, "最後の Alert から $1 時間"],
  [/^in ([\d,]+) cases?$/, "Case $1 件"],
  [/^([\d.]+%) \(([\d,]+) alerts?\)$/, "$1（$2 件）"],
  [/^([\d.]+) h overdue$/, "$1 時間超過"],
  [/^in ([\d.]+) h$/, "あと $1 時間"],
  [/^([\d,]+) cases match\. Select a column title to sort\.$/, "$1 件の Case が該当。列の名前を押すと並べ替えます。"],
  [/^Case: fraud \(([\d,]+)\)$/, "Case: 不正（$1）"],
  [/^Case (\d+) of this customer was closed as fraud \((\S+), (.+)\)\. This payment is one of the alerts of that case\.$/,
    "この顧客の Case $1 は、fraud として完了しています（$2、$3）。この支払いは、その Case の Alert の 1 つです。"],
  [/^Case (\d+) of this customer was closed as fraud \((\S+), (.+)\)\. This payment is not one of the alerts of that case\.$/,
    "この顧客の Case $1 は、fraud として完了しています（$2、$3）。この支払いは、その Case の Alert には入っていません。"],
  [/^Case (\d+) of this customer was closed as a false alarm \((\S+), (.+)\)\. This payment is one of the alerts of that case\.$/,
    "この顧客の Case $1 は、誤検知として完了しています（$2、$3）。この支払いは、その Case の Alert の 1 つです。"],
  [/^Case (\d+) of this customer was closed as a false alarm \((\S+), (.+)\)\. This payment is not one of the alerts of that case\.$/,
    "この顧客の Case $1 は、誤検知として完了しています（$2、$3）。この支払いは、その Case の Alert には入っていません。"],
  [/^Case (\d+) of this customer is open: the investigation is not finished\. This payment is one of the alerts of that case\.$/,
    "この顧客の Case $1 は、調査中です。この支払いは、その Case の Alert の 1 つです。"],
  [/^Case (\d+) of this customer is open: the investigation is not finished\. This payment is not one of the alerts of that case\.$/,
    "この顧客の Case $1 は、調査中です。この支払いは、その Case の Alert には入っていません。"],
  [/^([\d,]+) disputes match\. Select a column title to sort\.$/, "$1 件の Dispute が該当。列の名前を押すと並べ替えます。"],
  [/^(\d+) disputes of your merchant: open ones first, nearest deadline first\.$/, "あなたの加盟店の Dispute $1 件。Open のものが先で、期限の近い順です。"],
  [/^([\d,]+)–([\d,]+) of ([\d,]+)$/, "$3 件中 $1–$2"],
  [/^Sorted (\w+)\. Select to turn round\.$/, "並べ替え済み。押すと逆順にします。"],
  [/^Investigation notes \((\d+)\)$/, "調査メモ（$1）"],
  [/^Files \((\d+)\)$/, "ファイル（$1）"],
  [/^Alerts \((\d+) shown\)$/, "Alert（$1 件を表示）"],
  [/^Yes, close: ([\d,]+) fraud, ([\d,]+) not fraud$/, "はい、完了します（不正 $1 件、不正ではない $2 件）"],
  [/^The case is closed as fraud; ([\d,]+) of its payments as not fraud\.$/, "Case を不正として完了しました。$1 件の支払いは、不正ではないとしました。"],
  [/^The case is closed as (fraud|a false alarm)\.$/, "Case を完了しました。"],
  [/^Yes, (.+)$/, "はい、$1"],
  [/^(\d+) missing$/, "$1 件不足"],
  [/^Missing: (.+)\.$/, "不足: $1"],
  [/^Still missing: (.+)\.$/, "まだ不足: $1"],
  [/^Asked the merchant for: (.+) \((.+), (.+)\)$/, "加盟店に依頼: $1（$2、$3）"],
  [/^The team lead decided to accept the chargeback \((.+), (.+)\)$/, "チームリーダーが、Chargeback を受け入れると決めました（$1、$2）"],
  [/^The team lead decided to contest \((.+), (.+)\)$/, "チームリーダーが、反論すると決めました（$1、$2）"],
  [/^Missed deadline recorded: (.+)\. Loss: (.+) \((.+), (.+)\)$/, "過ぎた期限を記録: $1。損失: $2（$3、$4）"],
  [/^You were asked for: (.+) \((.+)\)$/, "依頼されています: $1（$2）"],
  [/^Missing evidence: (.+)\.$/, "不足している Evidence: $1"],
  [/^What the customer wrote \((\d+)\)$/, "顧客が書いたもの（$1）"],
  [/^Claims with their sources \((\d+)\)$/, "主張とその出典（$1）"],
  [/^Left out: not confirmed by the sources \((\d+)\)$/, "除いたもの: 出典で確認できなかった主張（$1）"],
  [/^Draft finished: (.+)\.$/, "下書きが終わりました: $1"],
  [/^Proposed\. Status: (.+)\.$/, "提案しました。状態: $1"],
  [/^(.+) \(missing\)$/, "$1（不足）"],
  [/^Waiting for your decision \((\d+)\)$/, "あなたの判断を待っているもの（$1）"],
  [/^(\d+) shown, newest first\.$/, "$1 件を表示。新しい順です。"],
  [/^(\d+) approvals?$/, "承認 $1 件"],
  [/^(\d+), one of them level 2$/, "$1 件（うち1件は L2）"],
  [/^Approval limits in force: (.+)\.$/, "適用中の承認の上限: $1"],
  [/^Executed and verified \((.+)\)\.$/, "実行し、確認しました（$1）。"],
  [/^The latest (\d+) entries\. Each row is chained to the one before it, so a changed or removed row is detected\.$/, "最新の $1 件。各行は前の行とつながっているので、変更や削除があれば検知できます。"],
  [/^Showing (\d+) of (\d+) customers \(those with the most links\)\.$/, "顧客 $2 人のうち $1 人を表示（つながりの多い順）。"],
  [/^(\d+) minutes$/, "$1 分"],
  [/^Reason for showing (\S+)$/, "$1 を表示する理由"],
  [/^hidden in (\d+:\d+)$/, "あと $1 で隠します"],
  [/^Remove (.+) from (\S+)\?$/, "$2 から $1 を外しますか？"],
  [/^Remove (.+) from (\S+)$/, "$2 から $1 を外す"],
  [/^Role to give to (\S+)$/, "$1 に付ける役割"],
  [/^Gave (.+) to (\S+)\. It holds from their next request and is in the audit log\.$/, "$2 に $1 を付けました。相手の次のリクエストから効き、監査ログに残ります。"],
  [/^Removed (.+) from (\S+)\. It holds from their next request and is in the audit log\.$/, "$2 から $1 を外しました。相手の次のリクエストから効き、監査ログに残ります。"],
  [/^About (case|dispute) (\S+)$/, "$1 $2 について"],
  [/^Not confirmed by the records \((\d+)\) — do not rely on these$/, "記録で確認できなかったもの（$1）— これらには頼らないでください"],
  [/^What was looked up \((\d+)\)$/, "調べたもの（$1）"],
  [/^Letter \((\d+) claims, each with sources\)$/, "文面（主張 $1 件、それぞれ出典つき）"],
  [/^Draft for (\S+): (.+)$/, "$1 の下書き: $2"],
  [/^Sent for approval\. It needs (\d+) approval\(s\); nothing is executed before that\.$/, "承認に回しました。承認が $1 件必要で、それまでは何も実行されません。"],
  [/^The request failed \((\d+)\)\.$/, "リクエストが失敗しました（$1）。"],
];

/**
 * A word of the console in Japanese, or the word itself. A word written in lower case inside a
 * sentence is found under its capital form, and a counted word keeps its count.
 * Example: word("delivery proof") -> "配送の証明"; word("5 × shared device") -> "共有端末 × 5".
 *
 * コンソールの言葉を日本語にする。なければ、そのまま返す。文の中で小文字になっている言葉は、
 * 大文字で始まる形で探す。
 */
function word(text) {
  const counted = /^(\d+) × (.+)$/.exec(text);
  if (counted) return `${word(counted[2])} × ${counted[1]}`;
  return JA.get(text) ?? JA.get(text.slice(0, 1).toUpperCase() + text.slice(1)) ?? text;
}

/**
 * A changing part of a text: one word, or words separated by commas, each translated when the
 * console knows it. Example: part("Order confirmation, Delivery proof") -> "注文確認、配送の証明".
 *
 * 文字の中の変わる部分: 言葉1つ、またはコンマで区切った言葉。コンソールが知っている言葉は、それぞれ訳す。
 */
function part(text) {
  const pieces = text.split(", ");
  const translated = pieces.map(word);
  return translated.some((piece, index) => piece !== pieces[index]) ? translated.join("、") : text;
}

/**
 * A text of the console in the language in use. In English, or when the text has no entry, the
 * text comes back unchanged; spaces around it are kept.
 * Example (Japanese): t("Log out") -> "ログアウト"; t("Missing: Delivery proof.") -> "不足: 配送の証明";
 * t("CB-77812") -> "CB-77812".
 *
 * コンソールの文字を、いま使っている言語で返す。英語のとき、または表にない文字は、そのまま返す。
 * 前後の空白は残す。
 */
export function t(text) {
  if (language !== "ja" || typeof text !== "string") return text;
  const core = text.trim();
  if (!core) return text;
  const start = text.indexOf(core);
  const before = text.slice(0, start);
  const after = text.slice(start + core.length);
  const exact = JA.get(core);
  if (exact !== undefined) return before + exact + after;
  if (core.length > 400) return text;
  // A list of the console's words ("Order confirmation, Delivery proof") or a counted word.
  // コンソールの言葉の並び（"Order confirmation, Delivery proof"）か、数の付いた言葉。
  // Only when every piece is such a word: a text from the records that happens to hold one is left alone.
  // どの部分もそういう言葉のときだけ。記録から来た文字が、たまたま1つ含んでいても、触らない。
  if (core.length < 120 && (core.includes(", ") || core.includes(" × "))) {
    const pieces = core.split(", ");
    if (pieces.every((piece) => word(piece) !== piece)) return before + pieces.map(word).join("、") + after;
  }
  for (const [pattern, japanese] of JA_PATTERNS) {
    const found = pattern.exec(core);
    if (found) return before + japanese.replace(/\$(\d)/g, (_, number) => part(found[Number(number)])) + after;
  }
  return text;
}
