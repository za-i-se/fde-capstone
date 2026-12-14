"""The console: one static page and its scripts, served by the API process.

There is no build step and no outside script. The page only calls the JSON API with the session
cookie, so everything it shows passed the same access checks as any other caller of the API, and
what a person may do is never decided here.

    static/index.html        the empty frame of the page
    static/console.css       all styling (the page carries no inline style)
    static/js/app.js         login, navigation, which screens a person gets
    static/js/api.js         the one place that calls the API
    static/js/dom.js         building elements from text only (never from HTML strings)
    static/js/format.js      dates, amounts and labels as text
    static/js/unmask.js      showing a clear value for at most five minutes
    static/js/cases.js       case queue
    static/js/rings.js       fraud rings and the graph (layout in ring_layout.js)
    static/js/disputes.js    dispute workbench
    static/js/actions.js     approval queue and privileged actions
    static/js/chat.js        copilot chat
    static/js/audit.js       audit log (compliance)

コンソール: 静的なページ1つと、そのスクリプト。API のプロセスが配る。

ビルドの手順も、外部のスクリプトもない。ページは、セッションの Cookie を付けて JSON の API を呼ぶだけ。
だから、ページが見せるものはすべて、API のほかの呼び出しと同じ権限の検査を通っている。
その人に何ができるかを、ここで決めることはない。
"""

from pathlib import Path

STATIC = Path(__file__).parent / "static"
INDEX = STATIC / "index.html"
