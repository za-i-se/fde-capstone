/**
 * The one place of the console that calls the API.
 *
 * Every call carries the session cookie (set by the server as HttpOnly, so no script here can
 * read it) and the header that marks a request of this page. The server refuses a request that
 * changes something without that header, which is what stops a form on another site from acting
 * with a logged-in person's cookie.
 *
 * コンソールの中で、API を呼ぶただ1つの場所。
 *
 * どの呼び出しにも、セッションの Cookie（サーバーが HttpOnly で設定するので、ここのスクリプトからは読めない）と、
 * このページのリクエストであることを示すヘッダーが付く。サーバーは、このヘッダーのない変更のリクエストを断る。
 * ほかのサイトのフォームが、ログイン中の人の Cookie で操作することを、これで止めている。
 */

const CONSOLE_HEADER = "riskcopilot-console";
let whenSignedOut = () => {};

/**
 * An answer of the API that is not a success. `message` is the sentence for the person.
 *
 * 成功ではない、API の答え。`message` は、本人に見せる文。
 */
export class ApiError extends Error {
  /**
   * In: the HTTP status (0 when the server did not answer) and the body of the answer.
   *
   * 入力: HTTP の状態（サーバーが答えなかったときは 0）と、答えの本文。
   */
  constructor(status, body) {
    super(describe(status, body || {}));
    this.status = status;
    this.fields = (body && body.fields) || [];
  }
}

/**
 * The sentence shown for an error answer.
 * Example: (422, {error: "The request is not valid.", fields: ["reason"]})
 *          -> "The request is not valid. Check: reason."
 *
 * エラーの答えに対して見せる文。
 */
export function describe(status, body) {
  let text = body.error || `The request failed (${status}).`;
  if (body.fields && body.fields.length) text += ` Check: ${body.fields.join(", ")}.`;
  if (body.reference) text += ` Reference: ${body.reference}.`;
  return text;
}

/**
 * Register what happens when the server says the session has ended (any 401 outside the login).
 *
 * サーバーが「セッションが終わった」と答えたとき（ログイン以外の 401）にすることを登録する。
 */
export function onSignedOut(handler) {
  whenSignedOut = handler;
}

/**
 * Call the API. In: the method, the path, a body (optional), extra headers. A file (a `Blob`) is
 * sent as it is, as the body of the request; anything else is sent as JSON.
 * Out: the parsed answer. Throws `ApiError` for every answer that is not a success.
 *
 * API を呼ぶ。入力: メソッド、パス、本体（省略できる）、追加のヘッダー。ファイル（`Blob`）は、そのまま
 * リクエストの本体として送る。それ以外は、JSON として送る。
 * 出力: 解釈済みの答え。成功ではない答えには、必ず `ApiError` を投げる。
 */
export async function call(method, path, body, extra = {}) {
  const headers = { "X-Requested-With": CONSOLE_HEADER, Accept: "application/json", ...extra };
  const options = { method, headers, credentials: "same-origin", cache: "no-store" };
  if (body instanceof Blob) {
    // The server reads what a file is from its content; the type sent here says only "bytes".
    // サーバーは、ファイルが何であるかを中身から読む。ここで送る種類は「バイト列」とだけ伝える。
    headers["Content-Type"] = "application/octet-stream";
    options.body = body;
  } else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new ApiError(0, { error: "The server did not answer. Check the connection and try again." });
  }
  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  if (!response.ok) {
    const error = new ApiError(response.status, data);
    if (response.status === 401 && path !== "/api/login") whenSignedOut(error);
    throw error;
  }
  return data;
}

/**
 * Read from the API. / API から読む。
 */
export function get(path) {
  return call("GET", path);
}

/**
 * Read from the API as the page itself, not as the person: for the numbers that are asked again
 * every few seconds. The server answers as usual but does not count it as the person being there,
 * so a page left open still reaches the end of its session.
 *
 * 人としてではなく、ページ自身として API から読む: 数秒ごとに尋ね直す数字のため。サーバーは、ふつうに答えるが、
 * 本人がそこにいる、とは数えない。だから、開いたままのページも、セッションの終わりに行き着く。
 */
export function watch(path) {
  return call("GET", path, undefined, { "X-Console-Watch": "numbers" });
}

/**
 * Send a change to the API. / API に、変更を送る。
 */
export function post(path, body = {}, extra = {}) {
  return call("POST", path, body, extra);
}

/**
 * Send a file to the API as the body of a request. Example: sendFile("/api/disputes/CB-1/evidence?declared_type=delivery_proof", file).
 *
 * ファイルを、リクエストの本体として API に送る。
 */
export function sendFile(path, file) {
  return call("POST", path, file);
}

/**
 * A new idempotency key. The console makes one when a proposal form is opened, not when the
 * button is pressed, so pressing twice (or a retry after a lost answer) sends the same key and
 * the server returns the first proposal instead of creating a second one.
 *
 * 新しい冪等性キー。コンソールは、ボタンを押したときではなく、提案のフォームを開いたときに作る。
 * だから、2回押しても（答えが届かずに送り直しても）同じキーが送られ、サーバーは2つ目を作らずに、
 * 最初の提案を返す。
 */
export function newKey() {
  return crypto.randomUUID().replaceAll("-", "");
}
