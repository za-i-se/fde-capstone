"""HTTP API entry point. Run with: uvicorn riskcopilot.api.main:app

The application is the routes of `routes.py` plus what every answer has in common:

    errors    a refusal by the access check is 403 with the sentence for the person; a missing
              record is 404; an invalid request is 422 with the names of the wrong fields and
              never their values; anything unexpected is 500 with a reference number, and the
              details go to the log (which is redacted)
    headers   no answer of the API may be cached, and pages may load scripts from this site only
    console   the static page of `riskcopilot.console` at `/`, its files under `/static`

HTTP API の入口。起動方法: uvicorn riskcopilot.api.main:app

アプリは、`routes.py` のルートと、すべての答えに共通するものからなる:

    エラー    権限の検査が断ったら 403（本人に見せる文つき）。記録がなければ 404。正しくないリクエストは 422
              （誤っていた項目の名前だけ。値は決して返さない）。想定外のことは 500 と参照番号で、
              詳細はログ（マスクされる）に出す
    ヘッダー  API の答えは、どれもキャッシュさせない。ページが読み込めるスクリプトは、このサイトのものだけ
    コンソール  `riskcopilot.console` の静的なページを `/` で、そのファイルを `/static` の下で配る
"""

import logging
import threading
import time
import uuid
from contextlib import asynccontextmanager

import anyio
import anyio.to_thread
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from riskcopilot import __version__, tracing
from riskcopilot.access.control import AccessDenied
from riskcopilot.access.dispute_steps import StepRejected
from riskcopilot.access.notes import NoteRejected
from riskcopilot.access.sessions import LOCKED, LoginRefused
from riskcopilot.access.uploads import UploadRejected
from riskcopilot.actions.workflow import ActionFailed
from riskcopilot.api.routes import router
from riskcopilot.api.services import Services
from riskcopilot.config import get_settings
from riskcopilot.console import INDEX, STATIC
from riskcopilot.log_safety import install_log_redaction
from riskcopilot.monitoring import metrics
from riskcopilot.release.manifest import check_at_startup

logger = logging.getLogger("riskcopilot.api")
# The policy lets a page load scripts, styles and data from this site only, and nothing inline.
# So text that reached a page as markup could still not run a script or send data elsewhere.
# この方針で、ページが読み込めるスクリプト・スタイル・データは、このサイトのものだけになる。インラインは不可。
# だから、仮に文章がマークアップとしてページに入り込んでも、スクリプトは動かず、
# データを外に送ることもできない。
SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": (
        "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


def _error(status: int, message: str, **more) -> JSONResponse:
    """An error answer in the one shape the console expects.

    コンソールが期待する、ただ1つの形のエラーの答え。
    """
    return JSONResponse({"error": message, **more}, status_code=status)


SEND_EVERY_SECONDS = 5.0
_stop_sending = threading.Event()


def start_sender(services: Services) -> threading.Thread:
    """Send what waits in the A2A outbox every few seconds, in a thread of its own, until the app stops.

    A failure of one round is logged by its kind only, and the next round tries again.

    A2A の outbox で待っているものを、数秒ごとに、専用のスレッドで送る。アプリが止まるまで続ける。
    1回の送りの失敗は、種類だけをログに出し、次の回にもう一度試す。
    """
    from riskcopilot.agents.outbox import deliver

    def loop() -> None:
        """One round after another. / 1回ずつ、繰り返す。"""
        while not _stop_sending.wait(SEND_EVERY_SECONDS):
            try:
                with services.pool.connection() as connection:
                    sent = deliver(connection, services.settings)
                if sent["completed"] or sent["failed"]:
                    logger.info("a2a outbox: %s", sent)
            except Exception as error:  # noqa: BLE001 - the next round tries again
                logger.warning("a2a outbox round failed (%s)", type(error).__name__)

    thread = threading.Thread(target=loop, name="a2a-outbox", daemon=True)
    thread.start()
    return thread


def create_app(services: Services | None = None) -> FastAPI:
    """Build the FastAPI application and register its routes.

    In: the shared services, or None to build them from the settings when they are first needed.
    It is a function so that each test can build a fresh application.

    FastAPI のアプリを作り、ルートを登録する。

    入力: 共有の部品。None なら、最初に必要になったときに、設定から作る。
    関数にしてあるのは、テストごとに新しいアプリを作れるようにするため。
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        """Set how many requests run at once; close the database pool when the application stops.

        同時に処理するリクエストの数を決める。アプリが止まるときに、接続のプールを閉じる。
        """
        if isinstance(app.state.services, Services):
            threads = app.state.services.settings.api_threads
            anyio.to_thread.current_default_thread_limiter().total_tokens = threads
        yield
        _stop_sending.set()
        if isinstance(app.state.services, Services):
            app.state.services.close()

    install_log_redaction()
    app = FastAPI(
        title="PaySentry Copilot",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
    )
    app.state.services = services or Services.from_settings(get_settings())
    # An API that is not the release it was deployed as does not start (no manifest: no check).
    # 配布されたリリースと違う API は、起動しない（一覧がなければ、確かめない）。
    app.state.release = check_at_startup(app.state.services.settings)
    if services is None:
        # Tracing is switched on by the process itself, not by a test that builds an application.
        # トレースを有効にするのは、プロセス自身。アプリを組み立てるテストではない。
        tracing.configure(app.state.services.settings, "api")
        # The same holds for the port of the API's own numbers: the process opens it, not a test.
        # API 自身の数字を出すポートも同じ: 開けるのはプロセスで、テストではない。
        settings = app.state.services.settings
        if metrics.serve(settings.metrics_port, settings.metrics_host):
            metrics.running("api", commit=(app.state.release or {}).get("commit", ""))
        # And so does the sender of the outbox to the dispute agent (ADR 0039).
        # dispute のエージェントへの outbox の送る係も同じ（ADR 0039）。
        if settings.dispute_agent_url:
            start_sender(app.state.services)
    app.include_router(router)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        """Add the headers every answer carries. / すべての答えに付けるヘッダーを足す。"""
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        return response

    @app.middleware("http")
    async def traced(request: Request, call_next):
        """One span per API request, named by its route; the answer carries the ID of the trace.

        The span holds the method, the route as written in the code ("/api/cases/{case_id}", so
        no ID of a record is in the name), the status and who asked. Static files and the health
        check are not traced.

        API のリクエスト1件につき、スパンを1つ。名前は、ルートから付ける。答えには、トレースの ID を付ける。
        スパンに入れるのは、メソッド、コードに書いたとおりのルート（"/api/cases/{case_id}"。だから、
        記録の ID は名前に入らない）、状態、誰が頼んだか。静的ファイルとヘルスチェックは、追わない。
        """
        if not request.url.path.startswith("/api/"):
            return await call_next(request)
        with tracing.span("api.request", http__method=request.method) as current:
            response = await call_next(request)
            route = getattr(request.scope.get("route"), "path", "") or "unmatched"
            current.rename(f"{request.method} {route}")
            current.set(http__route=route, http__status=response.status_code)
            if tracing.trace_id():
                response.headers["X-Trace-Id"] = tracing.trace_id()
            return response

    @app.middleware("http")
    async def measured(request: Request, call_next):
        """Count every API request and how long it took, by method, route and status.

        The route is the one written in the code, so no ID of a record becomes a label. A request
        that fails with an error nobody handled is counted as a 500 before the error goes on.
        Static files and the health check are not counted.

        API のリクエストを1件ずつ数え、かかった時間を、メソッド・route・状態ごとに記録する。

        route は、コードに書いたとおりのもの。だから、記録の ID が label になることはない。誰も
        処理しなかったエラーで失敗したリクエストは、エラーを先へ渡す前に、500 として数える。
        静的ファイルとヘルスチェックは、数えない。
        """
        if not request.url.path.startswith("/api/"):
            return await call_next(request)
        started, status = time.perf_counter(), 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            route = getattr(request.scope.get("route"), "path", "")
            metrics.observe_request(request.method, route, status, time.perf_counter() - started)

    @app.exception_handler(Exception)
    async def unexpected(request: Request, error: Exception) -> JSONResponse:
        """Anything else: a reference number for the person, the details for the (redacted) log.

        それ以外: 本人には参照番号を、詳細は（マスクされる）ログに。
        """
        reference = uuid.uuid4().hex[:8]
        logger.exception("unexpected error %s on %s %s", reference, request.method, request.url.path)
        return _error(
            500, "Something went wrong. Quote the reference when you report it.", reference=reference
        )

    @app.exception_handler(AccessDenied)
    async def denied(request: Request, refusal: AccessDenied) -> JSONResponse:
        """A refusal by the access check or by a rule; it was recorded where it was raised.

        権限の検査か、決まりが断った。記録は、断った場所で済んでいる。
        """
        return _error(403, refusal.reason)

    @app.exception_handler(LoginRefused)
    async def login_refused(request: Request, refusal: LoginRefused) -> JSONResponse:
        """A failed login: 401, or 429 while the user is locked. / ログインの失敗: 401。ロック中は 429。"""
        return _error(429 if refusal.reason == LOCKED else 401, refusal.reason)

    @app.exception_handler(LookupError)
    async def missing(request: Request, error: LookupError) -> JSONResponse:
        """The record that was asked for does not exist.

        Only a plain `LookupError` means that. A `KeyError` or an `IndexError` is a mistake in the
        code and is answered like any other unexpected error, so that it is not hidden as a 404.

        求められた記録が存在しない。
        その意味になるのは、素の `LookupError` だけ。`KeyError` や `IndexError` はコードの誤りなので、
        ほかの想定外のエラーと同じように答える。404 の陰に隠れないようにするため。
        """
        if type(error) is not LookupError:
            return await unexpected(request, error)
        return _error(404, "Not found.")

    @app.exception_handler(NoteRejected)
    async def note_rejected(request: Request, error: NoteRejected) -> JSONResponse:
        """A note that holds a clear value or is empty. / 平文の値を含むメモ、または空のメモ。"""
        return _error(422, str(error))

    @app.exception_handler(StepRejected)
    async def step_rejected(request: Request, error: StepRejected) -> JSONResponse:
        """A note on a dispute step that holds a clear value or is too long.

        dispute のステップのメモが、平文の値を含むか、長すぎる。
        """
        return _error(422, str(error))

    @app.exception_handler(UploadRejected)
    async def upload_rejected(request: Request, error: UploadRejected) -> JSONResponse:
        """A file of evidence that was not taken: too large, or not acceptable as it is.

        受け取らなかった証拠のファイル: 大きすぎる、または、そのままでは受け付けられない。
        """
        return _error(413 if "larger than" in error.reason else 422, error.reason)

    @app.exception_handler(ActionFailed)
    async def action_failed(request: Request, failure: ActionFailed) -> JSONResponse:
        """The simulator did not answer; the action keeps its status.

        シミュレーターが答えなかった。操作の状態は変わっていない。
        """
        return _error(503, failure.reason)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, error: RequestValidationError) -> JSONResponse:
        """An input in the wrong shape. The answer names the fields and never repeats what was sent.

        形の正しくない入力。答えには項目の名前だけを入れ、送られた値は繰り返さない。
        """
        fields = sorted({".".join(str(part) for part in item["loc"][1:]) for item in error.errors()})
        return _error(422, "The request is not valid.", fields=fields)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException) -> JSONResponse:
        """Answers raised by the routes themselves (401, 403), in the same shape as the others.

        ルート自身が出した答え（401、403）を、ほかと同じ形にする。
        """
        return _error(error.status_code, str(error.detail))

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/", include_in_schema=False)
    def console() -> FileResponse:
        """The console: one static page. Everything it shows, it asks the API for.

        コンソール: 静的なページ1つ。画面に出すものは、すべて API に尋ねる。
        """
        return FileResponse(INDEX, media_type="text/html")

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon() -> FileResponse:
        """The icon of the page, at the address browsers ask for on their own.

        ページのアイコン。ブラウザが自分から尋ねてくるアドレスで返す。
        """
        return FileResponse(STATIC / "favicon.svg", media_type="image/svg+xml")

    @app.get("/health")
    def health() -> dict[str, str]:
        """Liveness probe. It touches no database, stream or LLM, so it answers even when they are down.

        生存確認。DB、ストリーム、LLM に触れないので、それらが止まっていても応答する。
        """
        release = (app.state.release or {}).get("commit", "unmanaged")
        return {"status": "ok", "version": __version__, "env": get_settings().app_env, "release": release}

    return app


app = create_app()
