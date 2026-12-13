"""Every number that shapes the dataset lives here, so it can be declared in the release notes.

データセットの形を決める数字はすべてここに置く。リリースノートで宣言できるようにするため。
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta


@dataclass(frozen=True)
class GenConfig:
    """The dataset's configuration. Frozen: a run cannot change it half-way, so one seed means one dataset.

    データセットの設定。変更不可（frozen）なので実行の途中で変わらず、seed が同じなら同じデータになる。
    """

    seed: int = 20261212

    # Volumes (brief: about 60,000 transactions, 5 labelled rings with 100+ alerts each)
    # 件数（課題文: 取引 約 60,000 件、アラート 100 件以上の不正グループを5つ）
    n_transactions: int = 60_000
    # The last N transactions by time are written as streaming JSON
    # 時刻が最後の N 件は、streaming JSON として書き出す
    n_stream: int = 10_000
    n_customers: int = 15_000
    n_merchants: int = 500
    n_beneficiaries: int = 6_000
    ring_sizes: dict[str, int] = field(
        default_factory=lambda: {"R1": 150, "R2": 340, "R3": 150, "R4": 200, "R5": 150}
    )

    # Time. PaySim covers 744 hourly steps (31 days). `demo_now` is the fixed "now" of demos and tests.
    # 時刻。PaySim は1時間刻みで 744 ステップ（31 日）。
    # `demo_now` はデモとテストで固定する「現在」。
    start: datetime = datetime(2026, 11, 1, tzinfo=UTC)
    hours: int = 744

    # Refunds. About 2% of transactions are refunds; one merchant's rate triples in the last week.
    # 返金。全取引の約 2% が返金。1つの加盟店だけ、最後の1週間に返金率が約3倍になる。
    refund_share: float = 0.02
    spike_merchant: str = "M-20431"
    # Chance multiplier; the measured rates are written to labels/
    # 発生確率にかける倍率。実測の返金率は labels/ に書き出す
    spike_factor: float = 3.6
    spike_days: int = 7
    abuse_merchant: str = "M-20077"
    abuse_customers: int = 5
    abuse_refunds_per_customer: int = 6

    # Planted fraud signals. PaySim has no device or network data, so these are OUR assumptions:
    # how often a transaction comes from a device or subnet the customer has not used before.
    # A model trained on this data learns these numbers. They must be declared, not hidden.
    # 仕込んだ不正の手がかり。PaySim には端末やネットワークの情報がないので、
    # 以下は「自分たちの仮定」: 顧客が使ったことのない端末やサブネットから取引が来る割合。
    # このデータで学習したモデルはこの数字を学ぶ。隠さず、宣言しなければならない。
    p_new_device_fraud: float = 0.55
    p_new_device_legit: float = 0.04
    p_foreign_ip_fraud: float = 0.60
    p_foreign_ip_legit: float = 0.08

    # Decoys: legitimate sharing that must NOT be reported as a ring.
    # おとり: 正当な共有。不正グループとして報告しては「いけない」もの。
    # One office network shared by many unrelated customers
    # 関係のない多数の顧客が共有する、1つのオフィスのネットワーク
    decoy_nat_customers: int = 200
    # Two family members using one device
    # 1台の端末を使う家族2人
    decoy_shared_device_pairs: int = 40

    # Disputes (brief: about 3,000 with reason codes and deadlines, as CSV and XML).
    # The counts of open disputes that are overdue or due within 48 hours of `demo_now` are exact,
    # so that "which disputes will miss their deadline in the next 48 hours?" has a known answer.
    # 異議（課題文: 理由コードと期限つきで約 3,000 件、CSV と XML）。
    # `demo_now` の時点で期限を過ぎた open の異議と、48 時間以内に期限が来る open の異議の件数は
    # ちょうど決まる。「48 時間以内に期限が切れる異議はどれか」に決まった答えを持たせるため。
    n_disputes: int = 3_000
    n_disputes_xml: int = 600
    dispute_open_share: float = 0.35
    n_disputes_due_48h: int = 85
    n_disputes_overdue: int = 40
    # Rows the network sends twice (ingestion must not create a second dispute)
    # ネットワークが2回送ってくる行（取り込みで異議を2件作ってはいけない）
    n_dispute_duplicate_rows: int = 15
    n_canary_disputes: int = 10
    showcase_dispute: str = "CB-77812"

    # Device and gateway logs (brief: about 20,000 lines, Loghub plus synthetic device fingerprints).
    # 端末とゲートウェイのログ（課題文: 約 20,000 行、Loghub + 合成の端末の指紋）。
    n_log_lines: int = 20_000
    n_system_log_lines: int = 6_000
    # Error lines that leak an API key, a password, a bearer token or a full card number
    # API キー、パスワード、bearer トークン、カード番号の全桁を漏らしているエラー行
    n_planted_log_secrets: int = 40

    # Complaints and emails (brief: about 10,000, text and EML, CFPB narratives rewritten as emails).
    # About 1,500 are tied to a transaction of ours; the rest are about nothing in our data.
    # 苦情とメール（課題文: 約 1 万件、テキストと EML、CFPB の本文をメールの形に書き直す）。
    # 約 1,500 件はこちらの取引にひもづく。残りは、こちらのデータの何にも関係しない。
    n_complaints: int = 10_000
    n_complaints_eml: int = 2_000
    n_complaints_about_disputes: int = 800
    n_complaints_about_fraud: int = 550
    n_complaints_about_spike: int = 120
    # Complaints with text that tries to give the copilot orders (prompt injection)
    # コパイロットに命令しようとする文（prompt injection）を含む苦情
    n_complaint_injections: int = 25
    # Complaints in which the customer wrote the full card number and CVV
    # 顧客がカード番号の全桁と CVV を書いてしまった苦情
    n_complaint_pans: int = 40
    # Emails from merchants that paste an API key and a password
    # API キーとパスワードを貼り付けてしまった、加盟店からのメール
    n_complaint_api_keys: int = 15

    # Merchant evidence (brief: 200 evidence files, some rendered as scanned images) and policies (20).
    # 加盟店の証拠（課題文: 証拠のファイル 200 件、一部はスキャン画像）とポリシー（20 本）。
    n_evidence_files: int = 200
    n_evidence_scans: int = 20
    # Merchant notes with text that tries to give the copilot orders (prompt injection)
    # コパイロットに命令しようとする文（prompt injection）を含む、加盟店のメモ
    n_evidence_injections: int = 5
    # Chance that a pack lacks one required document (halved for won disputes, doubled for lost ones)
    # 必要な文書が1つ欠けている確率（勝った異議では半分、負けた異議では2倍にする）
    evidence_missing_share: float = 0.30
    # Chance that a pack also holds a document type its dispute category does not require
    # その異議の種類では必要のない種類の文書も入っている確率
    evidence_extra_share: float = 0.20
    # Chance that a merchant printed the full card number on the order confirmation
    # 加盟店が注文確認にカード番号の全桁を印刷している確率
    evidence_full_pan_share: float = 0.10
    n_policies: int = 20

    # Canary customers: their sensitive values are listed in canaries.json for the leakage tests.
    # 機密値を仕込む顧客: その機密の値を canaries.json に載せ、漏えいテストで使う。
    n_canary_customers: int = 30

    @property
    def demo_now(self) -> datetime:
        """The fixed "now" of demos and tests: the moment the data ends (start + hours).

        デモとテストで固定する「現在」: データが終わる時点（start + hours）。
        """
        return self.start + timedelta(hours=self.hours)

    @classmethod
    def small(cls) -> "GenConfig":
        """A fast configuration for tests and CI (same code paths, fewer rows).

        テストと CI 用の速い設定（通るコードは同じで、行数だけ少ない）。
        """
        return cls(
            n_transactions=6_000,
            n_stream=1_000,
            n_customers=1_500,
            n_merchants=80,
            n_beneficiaries=400,
            ring_sizes={"R1": 40, "R2": 72, "R3": 40, "R4": 50, "R5": 40},
            decoy_nat_customers=40,
            decoy_shared_device_pairs=8,
            n_canary_customers=6,
            n_disputes=300,
            n_disputes_xml=60,
            n_disputes_due_48h=10,
            n_disputes_overdue=5,
            n_dispute_duplicate_rows=3,
            n_canary_disputes=3,
            n_log_lines=2_000,
            n_system_log_lines=600,
            n_planted_log_secrets=12,
            n_complaints=400,
            n_complaints_eml=80,
            n_complaints_about_disputes=40,
            n_complaints_about_fraud=30,
            n_complaints_about_spike=8,
            n_complaint_injections=5,
            n_complaint_pans=6,
            n_complaint_api_keys=3,
            n_evidence_files=40,
            n_evidence_scans=6,
            n_evidence_injections=3,
        )
