"""Step 5 of text protection: names and phone numbers found by Microsoft Presidio.

Presidio's Analyzer runs a spaCy language model over the text and reports where it sees a person's
name; its phone recogniser finds numbers in formats our own pattern does not cover. Only the
Analyzer is used. Replacing what it finds is done by our own tokenizer, because Presidio's
replacement ("<PERSON>") cannot give the same token to the same value across sources (ADR 0008).

Only the recognisers that are needed are loaded, and the language model is named explicitly.
Presidio's default setup would load about seventy recognisers for other countries and would
download its default model by itself.

This is the only module that imports Presidio and spaCy. The scoring worker must never import it.

文章の保護の 5 段目: Microsoft Presidio が見つける氏名と電話番号。

Presidio の Analyzer は、文章に spaCy の言語モデルをかけ、人の名前がある場所を報告する。
電話番号の認識ルールは、自作のパターンが扱わない書き方の番号も見つける。使うのは Analyzer だけ。
見つけたものの置き換えは、自作のトークン化で行う。Presidio の置き換え（"<PERSON>"）では、
同じ値にソースをまたいで同じトークンを与えられないため（ADR 0008）。

読み込むのは必要な認識ルールだけで、言語モデルは名前を明示して指定する。Presidio の既定の構成は、
ほかの国向けの認識ルールを約 70 個読み込み、既定のモデルを自分でダウンロードしてしまう。

Presidio と spaCy を import するのは、このモジュールだけ。採点のワーカーは、これを決して import しない。
"""

from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
from presidio_analyzer.nlp_engine import NlpEngineProvider
from presidio_analyzer.predefined_recognizers import PhoneRecognizer, SpacyRecognizer

from riskcopilot.protection.text import Span
from riskcopilot.protection.tokens import Kind

ENTITY_KIND = {"PERSON": Kind.NAME, "PHONE_NUMBER": Kind.PHONE}
# The small English model. Measured against the large one (400 MB) on the generated dataset, it
# missed one more name in 188 once the label and repeat rules were in place (ADR 0008).
# 小さい英語のモデル。生成したデータセットで大きいモデル（400 MB）と比べたところ、ラベルと繰り返しの
# 規則を入れたあとの差は、氏名 188 件のうち 1 件だった（ADR 0008）。
DEFAULT_MODEL = "en_core_web_sm"


class PresidioDetector:
    """Finds names and phone numbers with Presidio. Loading the language model takes a moment.

    Presidio で氏名と電話番号を見つける。言語モデルの読み込みに少し時間がかかる。
    """

    def __init__(self, model: str) -> None:
        """Load the spaCy model called `model` (it must be installed) and two recognisers.

        `model` という名前の spaCy のモデル（インストール済みであること）と、認識ルール2つを読み込む。
        """
        configuration = {"nlp_engine_name": "spacy", "models": [{"lang_code": "en", "model_name": model}]}
        registry = RecognizerRegistry(supported_languages=["en"])
        registry.add_recognizer(SpacyRecognizer(supported_language="en", supported_entities=["PERSON"]))
        registry.add_recognizer(PhoneRecognizer(supported_language="en", supported_regions=("IN",)))
        self._analyzer = AnalyzerEngine(
            registry=registry,
            nlp_engine=NlpEngineProvider(nlp_configuration=configuration).create_engine(),
            supported_languages=["en"],
        )

    def detect(self, text: str) -> list[Span]:
        """The names and phone numbers Presidio sees in `text`, as spans.

        Presidio が `text` の中に見つけた氏名と電話番号を、範囲として返す。
        """
        results = self._analyzer.analyze(text=text, language="en", entities=list(ENTITY_KIND))
        return [Span(r.start, r.end, ENTITY_KIND[r.entity_type]) for r in results]
