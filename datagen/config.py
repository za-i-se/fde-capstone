"""Every number that shapes the dataset lives here, so it can be declared in the release notes."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta


@dataclass(frozen=True)
class GenConfig:
    seed: int = 20261212

    # Volumes (brief: about 60,000 transactions, 5 labelled rings with 100+ alerts each)
    n_transactions: int = 60_000
    n_stream: int = 10_000  # the last N transactions by time are written as streaming JSON
    n_customers: int = 15_000
    n_merchants: int = 500
    n_beneficiaries: int = 6_000
    ring_sizes: dict[str, int] = field(
        default_factory=lambda: {"R1": 150, "R2": 340, "R3": 150, "R4": 200, "R5": 150}
    )

    # Time. PaySim covers 744 hourly steps (31 days). `demo_now` is the fixed "now" of demos and tests.
    start: datetime = datetime(2026, 11, 1, tzinfo=UTC)
    hours: int = 744

    # Refunds. About 2% of transactions are refunds; one merchant's rate triples in the last week.
    refund_share: float = 0.02
    spike_merchant: str = "M-20431"
    spike_factor: float = 3.6  # chance multiplier; the measured rates are written to labels/
    spike_days: int = 7
    abuse_merchant: str = "M-20077"
    abuse_customers: int = 5
    abuse_refunds_per_customer: int = 6

    # Planted fraud signals. PaySim has no device or network data, so these are OUR assumptions:
    # how often a transaction comes from a device or subnet the customer has not used before.
    # A model trained on this data learns these numbers. They must be declared, not hidden.
    p_new_device_fraud: float = 0.55
    p_new_device_legit: float = 0.04
    p_foreign_ip_fraud: float = 0.60
    p_foreign_ip_legit: float = 0.08

    # Decoys: legitimate sharing that must NOT be reported as a ring.
    decoy_nat_customers: int = 200  # one office network shared by many unrelated customers
    decoy_shared_device_pairs: int = 40  # two family members using one device

    # Canary customers: their sensitive values are listed in canaries.json for the leakage tests.
    n_canary_customers: int = 30

    @property
    def demo_now(self) -> datetime:
        return self.start + timedelta(hours=self.hours)

    @classmethod
    def small(cls) -> "GenConfig":
        """A fast configuration for tests and CI (same code paths, fewer rows)."""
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
        )
