"""Tracing: what one piece of work passed through, and how long each part took.

A trace is one more exit for data. Everything in this application that leaves through it goes
through this module, and the module is built so that a span cannot carry a value by accident:

    names         spans are made here only (`span`, `record`); a test fails on any other use of
                  the OpenTelemetry API in the application
    attributes    only the names in `ALLOWED` are kept: IDs, tokens, counts, versions, outcomes,
                  durations. A text passes the same net as a log line (`make_safe`) and is cut
                  to 200 characters. Prompts, answers and document texts have no name here
    errors        a failed span records the kind of the error, never its message or its stack
    at the exit   `SafeExporter` applies the same rules again to whatever reaches it, so a span
                  made past this module would still be filtered

A trace crosses the event stream in the headers of the message (`headers`, and `record` with
`parent`). Not every transaction is traced: ingestion picks a share by the transaction's ID
(`sampled`), and the worker traces every transaction that raised an alert whether or not it was
picked. Nothing here waits for the collector: spans are sent in the background and dropped when
it does not answer. Without a configured endpoint, tracing does nothing.

This module loads no language-model code; the scoring worker uses it.

トレース: 1つの仕事がどこを通り、それぞれに何秒かかったか。

トレースは、データのもう1つの出口。このアプリからトレースとして出ていくものは、すべてこのモジュールを通る。
そして、スパンがうっかり値を運べないように作ってある:

    名前          スパンを作るのは、ここだけ（`span`、`record`）。アプリのほかの場所で OpenTelemetry の
                  API を使うと、テストが失敗する
    属性          残すのは、`ALLOWED` にある名前だけ: ID、トークン、件数、版、結果、所要時間。
                  文字列は、ログの行と同じ安全網（`make_safe`）に通し、200 文字で切る。
                  プロンプト、答え、文書の本文には、ここに名前がない
    エラー        失敗したスパンには、エラーの種類だけを記録する。メッセージやスタックは記録しない
    出口で        `SafeExporter` が、届いたものすべてに、同じ決まりをもう一度当てる。
                  このモジュールを通らずに作られたスパンも、ここで落とされる

トレースは、メッセージのヘッダーに載って、イベントストリームをまたぐ
（`headers` と、`parent` つきの `record`）。
取引は、すべてを追うわけではない: 取り込みが、取引の ID から一定の割合を選ぶ（`sampled`）。ワーカーは、
選ばれたかどうかにかかわらず、アラートが出た取引をすべて追う。ここでは、何も収集先を待たない:
スパンは裏で送り、収集先が答えなければ捨てる。送り先が設定されていなければ、トレースは何もしない。

このモジュールは、言語モデルのコードを読み込まない。採点ワーカーが使うため。
"""

import hashlib
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager

from opentelemetry import context as otel_context
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.trace import Status, StatusCode
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

from riskcopilot.config import Settings
from riskcopilot.log_safety import make_safe

# The only attribute names a span may carry. Each is an ID, a token, a count, a version, an
# outcome or a duration. The names starting with "llm." and "openinference." are the ones a
# trace viewer for language models reads.
# スパンが持ってよい属性の名前は、これだけ。どれも、ID・トークン・件数・版・結果・所要時間。
# "llm." と "openinference." で始まる名前は、言語モデル向けのトレースの画面が読むもの。
ALLOWED = frozenset(
    {
        "txn.id", "txn.kind", "txn.outcome", "ingest.source", "stream.topic",
        "score.value", "score.band", "score.reasons", "model.version", "alert.raised",
        "case.id", "ring.id", "rings.changed", "dispute.id", "merchant.id",
        "http.method", "http.route", "http.status", "user.id",
        "copilot.status", "copilot.rounds", "copilot.statements_kept", "copilot.statements_dropped",
        "copilot.has_draft", "copilot.has_proposal", "prompt.version",
        "tool.name", "tool.outcome", "search.mode", "search.hits", "search.kind",
        "draft.status", "draft.claims_kept", "draft.claims_dropped",
        "action.id", "action.type", "action.status", "action.step", "action.outcome",
        "llm.purpose", "llm.model_name", "llm.outcome", "llm.token_count.prompt",
        "llm.token_count.completion", "llm.seconds", "openinference.span.kind",
        "release.commit", "error.kind",
    }
)  # fmt: skip
MAX_TEXT = 200
SCOPE = "riskcopilot"
_PROPAGATOR = TraceContextTextMapPropagator()

_provider: TracerProvider | None = None
_sample_ratio = 0.0


def safe_attributes(attributes: Mapping[str, object]) -> dict[str, object]:
    """Keep the attributes a span may carry, in a form that cannot hold a clear value.

    In: any names and values. Out: only the names of `ALLOWED`; numbers and booleans as they are;
    a text through the log safety net and cut to 200 characters; a list as a list of such texts.
    Example: {"txn.id": "T-1", "prompt": "..."} -> {"txn.id": "T-1"}.

    スパンが持ってよい属性だけを、平文の値を入れられない形にして残す。
    出力: `ALLOWED` にある名前だけ。数と真偽値はそのまま。文字列は、ログの安全網に通して 200 文字で切る。
    並びは、そうした文字列の並びにする。
    """
    kept: dict[str, object] = {}
    for name, value in attributes.items():
        if name not in ALLOWED or value is None:
            continue
        if isinstance(value, bool | int | float):
            kept[name] = value
        elif isinstance(value, str):
            kept[name] = make_safe(value)[:MAX_TEXT]
        elif isinstance(value, Sequence):
            kept[name] = [make_safe(str(item))[:MAX_TEXT] for item in value][:20]
        else:
            kept[name] = make_safe(str(value))[:MAX_TEXT]
    return kept


class SafeExporter(SpanExporter):
    """The last check before spans leave: filter again, whatever made the span.

    A span that reaches the exporter is copied with its name through the safety net, only the
    allowed attributes, no events and no error text. So the rules hold even for a span that was
    not made by this module.

    スパンが出ていく前の、最後の検査: 誰が作ったスパンでも、もう一度ふるいにかける。
    届いたスパンは、名前を安全網に通し、許された属性だけを残し、イベントとエラーの文面を除いた写しにして送る。
    だから、このモジュールが作っていないスパンにも、決まりが効く。
    """

    def __init__(self, inner: SpanExporter) -> None:
        """In: the exporter that actually sends. / 入力: 実際に送る exporter。"""
        self.inner = inner

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        """Send filtered copies of the spans. / スパンの、ふるいにかけた写しを送る。"""
        return self.inner.export([self._filtered(span) for span in spans])

    def shutdown(self) -> None:
        """Stop the inner exporter. / 中の exporter を止める。"""
        self.inner.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        """Send what is waiting. / 待っているものを送る。"""
        return self.inner.force_flush(timeout_millis)

    @staticmethod
    def _filtered(span: ReadableSpan) -> ReadableSpan:
        """A copy of a span that holds only what may leave. / 出してよいものだけを持つ、スパンの写し。"""
        return ReadableSpan(
            name=make_safe(span.name)[:MAX_TEXT],
            context=span.context,
            parent=span.parent,
            resource=span.resource,
            attributes=safe_attributes(span.attributes or {}),
            events=(),
            links=(),
            kind=span.kind,
            status=Status(span.status.status_code),
            start_time=span.start_time,
            end_time=span.end_time,
            instrumentation_scope=span.instrumentation_scope,
        )


def configure(settings: Settings, service: str, exporter: SpanExporter | None = None) -> bool:
    """Switch tracing on for this process, if an endpoint is configured (or an exporter is given).

    In: the settings (`trace_endpoint`, `trace_sample_ratio`), the name of this process as the
    trace viewer shows it ("api", "worker", "ingestion"), and for tests an exporter to use
    in place of the network. Out: whether tracing is on.

    送り先が設定されていれば（または exporter が渡されれば）、このプロセスのトレースを有効にする。
    入力: 設定、トレースの画面に出るこのプロセスの名前、テストではネットワークの代わりに使う exporter。
    出力: トレースが有効になったかどうか。
    """
    global _provider, _sample_ratio
    shutdown()
    if exporter is None:
        if not settings.trace_endpoint:
            return False
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        exporter = OTLPSpanExporter(endpoint=settings.trace_endpoint, timeout=5)
        processor = BatchSpanProcessor(SafeExporter(exporter))
    else:
        from opentelemetry.sdk.trace.export import SimpleSpanProcessor

        processor = SimpleSpanProcessor(SafeExporter(exporter))
    resource = Resource.create(
        {
            "service.name": f"riskcopilot-{service}",
            "deployment.environment": settings.app_env,
            "openinference.project.name": settings.trace_project,
        }
    )
    _provider = TracerProvider(resource=resource)
    _provider.add_span_processor(processor)
    _sample_ratio = settings.trace_sample_ratio
    return True


def shutdown() -> None:
    """Send what is waiting and switch tracing off. / 待っているスパンを送り、トレースを無効にする。"""
    global _provider, _sample_ratio
    if _provider is not None:
        _provider.shutdown()
    _provider, _sample_ratio = None, 0.0


def active() -> bool:
    """Whether tracing is on in this process. / このプロセスで、トレースが有効かどうか。"""
    return _provider is not None


def sampled(key: str) -> bool:
    """Whether the transaction with this ID is one of those that are traced from ingestion on.

    The choice follows from the ID alone, so every process makes the same one.
    Example: with a ratio of 0.05 about one ID in twenty gives True; with tracing off, always False.

    この ID の取引が、取り込みから追う対象かどうか。
    ID だけから決まるので、どのプロセスでも同じ答えになる。
    """
    if _provider is None or _sample_ratio <= 0:
        return False
    bucket = int.from_bytes(hashlib.sha256(key.encode()).digest()[:4], "big") / 0xFFFFFFFF
    return bucket < _sample_ratio


class Handle:
    """What code inside a span may do with it: add allowed attributes. / スパンの中のコードができること。"""

    def __init__(self, span: trace.Span) -> None:
        """In: the span. / 入力: スパン。"""
        self._span = span

    def set(self, **attributes: object) -> None:
        """Add attributes; names outside `ALLOWED` are dropped. Dots are written as "__".

        Example: handle.set(copilot__status="answered") sets "copilot.status".

        属性を足す。`ALLOWED` にない名前は捨てる。点は "__" で書く。
        """
        for name, value in safe_attributes(
            {key.replace("__", "."): v for key, v in attributes.items()}
        ).items():
            self._span.set_attribute(name, value)

    def rename(self, name: str) -> None:
        """Give the span its final name, once it is known (the route of a request).

        スパンに、あとから分かった名前を付ける（リクエストのルート）。
        """
        self._span.update_name(make_safe(name)[:MAX_TEXT])


def annotate(**attributes: object) -> None:
    """Add allowed attributes to the span that is current (the request a function runs in).

    Example: annotate(user__id="u-analyst-1"). Without a current span this does nothing.

    いま有効なスパン（関数が動いているリクエスト）に、許された属性を足す。
    """
    Handle(trace.get_current_span()).set(**attributes)


@contextmanager
def span(name: str, **attributes: object) -> Iterator[Handle]:
    """A span around a piece of work, as a child of the span that is current.

    In: its name and attributes (dots written as "__": `txn__id="T-1"`). An error inside marks
    the span as failed with the kind of the error, and goes on to the caller unchanged.
    Without tracing configured this does nothing.

    仕事のひとかたまりを囲むスパン。いま有効なスパンの子になる。
    入力: 名前と属性（点は "__" で書く）。中でエラーが起きたら、スパンを失敗にしてエラーの種類を記録し、
    エラーはそのまま呼んだ側に渡す。トレースが設定されていなければ、何もしない。
    """
    if _provider is None:
        yield Handle(trace.INVALID_SPAN)
        return
    named = safe_attributes({key.replace("__", "."): value for key, value in attributes.items()})
    tracer = _provider.get_tracer(SCOPE)
    with tracer.start_as_current_span(
        name, attributes=named, record_exception=False, set_status_on_exception=False
    ) as current:
        try:
            yield Handle(current)
        except BaseException as error:
            current.set_attribute("error.kind", type(error).__name__)
            current.set_status(Status(StatusCode.ERROR))
            raise


def record(
    name: str,
    start_ns: int,
    end_ns: int,
    parent: Mapping[str, str] | otel_context.Context | None = None,
    **attributes: object,
) -> otel_context.Context | None:
    """A span for work that is already done, with the times it was measured at.

    The worker uses this: it measures every transaction and decides afterwards whether there
    is something to trace. In: the name, start and end in nanoseconds since 1970, the parent
    (the headers of a message, or what an earlier `record` returned; None for the current span),
    and attributes. Out: the context for children of this span, or None when tracing is off.

    すでに終わった仕事のスパンを、測っておいた時刻で作る。
    ワーカーが使う: どの取引も測っておき、追うものがあるかどうかを、あとから決める。
    入力: 名前、開始と終了（1970 年からのナノ秒）、親（メッセージのヘッダーか、前の `record` の戻り値。
    None なら、いま有効なスパン）、属性。出力: このスパンの子のための context。トレースが無効なら None。
    """
    if _provider is None:
        return None
    # A context is itself a mapping, so it is told apart from message headers by its type.
    # context そのものも mapping なので、メッセージのヘッダーとは、型で見分ける。
    if parent is not None and not isinstance(parent, otel_context.Context):
        parent = _PROPAGATOR.extract(dict(parent))
    named = safe_attributes({key.replace("__", "."): value for key, value in attributes.items()})
    made = _provider.get_tracer(SCOPE).start_span(name, context=parent, start_time=start_ns, attributes=named)
    made.end(end_time=end_ns)
    return trace.set_span_in_context(made, parent)


def headers() -> dict[str, str]:
    """The current span as message headers, so that another process can continue the trace.

    Example: {"traceparent": "00-<trace id>-<span id>-01"}; {} when there is no current span.

    いま有効なスパンを、メッセージのヘッダーにする。別のプロセスが、同じトレースを続けられるように。
    """
    carrier: dict[str, str] = {}
    if _provider is not None:
        _PROPAGATOR.inject(carrier)
    return carrier


def trace_id() -> str:
    """The ID of the current trace as 32 hex digits, or "" when there is none.

    いま有効なトレースの ID（16 進 32 桁）。なければ ""。
    """
    current = trace.get_current_span().get_span_context()
    return f"{current.trace_id:032x}" if current.is_valid else ""
