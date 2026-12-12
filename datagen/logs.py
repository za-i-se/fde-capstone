"""Device and gateway logs as JSON lines: synthetic device events plus real system logs from Loghub.

Three kinds of lines share one file, as they would in a log pipeline:
  - device-sdk: what the app on the customer's phone reports (logins, device checks);
  - gateway:    what the payment gateway reports (authorised and declined payments, errors);
  - syslog:     web server and system logs. The real file uses Loghub's Apache, OpenSSH and Linux
                samples (https://github.com/logpai/loghub); tests and CI use a stand-in.

The logs are raw: they contain clear emails, device fingerprints and IP addresses, and a few error
lines leak a secret (an API key, a password, a bearer token, a full card number with its CVV).
Every planted secret is listed in canaries.json. Loghub's lines are not anonymised by their authors
either: they contain real IP addresses and user names inside free text.

端末とゲートウェイのログ（JSON lines）: 合成の端末イベントと、Loghub の本物のシステムログ。

ログの流れの中でそうなるように、3種類の行が1つのファイルに混ざっている:
  - device-sdk: 顧客のスマホのアプリが報告するもの（ログイン、端末の確認）
  - gateway:    決済ゲートウェイが報告するもの（承認・拒否された支払い、エラー）
  - syslog:     Web サーバーとシステムのログ。本番のファイルは Loghub の Apache・OpenSSH・Linux の
                サンプル（https://github.com/logpai/loghub）を使い、テストと CI は代用データを使う。

ログは生のまま: メール、端末の指紋、IP アドレスが平文で入り、一部のエラー行はシークレット
（API キー、パスワード、bearer トークン、CVV つきのカード番号の全桁）を漏らしている。
仕込んだシークレットはすべて canaries.json に載せる。Loghub の行も作者が匿名化していないので、
自由な文章の中に本物の IP アドレスとユーザー名が入っている。
"""

import base64
import string
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from datagen.config import GenConfig
from datagen.entities import BINS, RING_BIN_RANGE, make_pan, random_ip

# Loghub sample files, and the host each one is attributed to in our log file.
# Loghub のサンプルファイルと、ログの中でそれぞれを割り当てるホスト名。
SYSTEM_LOG_FILES = {
    "apache": ("Apache_2k.log", "web-01"),
    "sshd": ("OpenSSH_2k.log", "bastion-01"),
    "linux": ("Linux_2k.log", "app-01"),
}
DEVICE_OS = ["Android 14", "Android 15", "iOS 17.6", "iOS 18.1"]
APP_VERSIONS = ["5.2.0", "5.2.1", "5.3.0"]
# Why a card payment is declined: (response code, message, share in ordinary traffic, share in card testing).
# カード払いが拒否される理由:（応答コード、メッセージ、通常の割合、カードテストでの割合）。
DECLINES = [
    ("51", "Insufficient funds", 0.45, 0.05),
    ("05", "Do not honour", 0.30, 0.20),
    ("54", "Expired card", 0.10, 0.20),
    ("14", "Invalid card number", 0.05, 0.25),
    ("N7", "CVV mismatch", 0.10, 0.30),
]


def load_system_logs(folder: Path, lines_per_source: int) -> dict[str, list[str]]:
    """Read the Loghub sample files from `folder`, keeping at most `lines_per_source` lines of each.

    Out: {"apache": [...], "sshd": [...], "linux": [...]}, the raw lines in their original order.

    `folder` から Loghub のサンプルファイルを読む。それぞれ最大 `lines_per_source` 行を使う。

    出力: {"apache": [...], "sshd": [...], "linux": [...]}。元の順序のままの生の行。
    """
    logs = {}
    for program, (filename, _) in SYSTEM_LOG_FILES.items():
        text = (folder / filename).read_text(encoding="utf-8", errors="replace")
        logs[program] = [line for line in text.splitlines() if line.strip()][:lines_per_source]
    return logs


def synthetic_system_logs(lines_per_source: int, rng: np.random.Generator) -> dict[str, list[str]]:
    """A stand-in for Loghub with the same three line formats, for tests and CI (no download needed).

    The addresses are in the shared 100.64.0.0/10 range, so nothing here points at a real host.

    Loghub の代用データ。行の形は同じ3種類。テストと CI 用（ダウンロード不要）。

    アドレスは共用の 100.64.0.0/10 の範囲なので、実在のホストを指すものはない。
    """
    users = ["admin", "oracle", "test", "webmaster", "deploy"]
    logs: dict[str, list[str]] = {program: [] for program in SYSTEM_LOG_FILES}
    for i in range(lines_per_source):
        clock = f"{i // 3600 % 24:02d}:{i // 60 % 60:02d}:{i % 60:02d}"
        pid, user, ip = int(rng.integers(1000, 30000)), rng.choice(users), random_ip(rng)
        logs["apache"].append(
            f"[Sun Nov 01 {clock} 2026] [error] mod_jk child workerEnv in error state {pid % 9}"
        )
        logs["sshd"].append(f"Nov  1 {clock} bastion sshd[{pid}]: Invalid user {user} from {ip}")
        logs["linux"].append(
            f"Nov  1 {clock} app sshd(pam_unix)[{pid}]: authentication failure; logname= uid=0 rhost={ip}"
        )
    return logs


def make_log_events(
    txns: pd.DataFrame,
    customers: pd.DataFrame,
    system_logs: dict[str, list[str]],
    cfg: GenConfig,
    rng: np.random.Generator,
) -> tuple[list[dict], pd.DataFrame, list[dict]]:
    """Create every log line, in time order, so that the file has exactly `cfg.n_log_lines` lines.

    The synthetic part is split into: two events for each of a set of purchases (every ring and
    canary purchase is in that set), declined card payments, a burst of declines from the
    card-testing ring R2 in the last 30 minutes, logins, and gateway errors that leak a secret.

    In: all transactions joined with their labels, the customers, the system log lines, the configuration.
    Out: (the events as dicts ready to be written, the labels of the events, the planted secrets).

    ログの行をすべて時刻順に作る。ファイルがちょうど `cfg.n_log_lines` 行になるようにする。

    合成の部分の内訳: 選んだ購入それぞれにイベント2つ（不正グループと機密値の顧客の購入は必ず含む）、
    拒否されたカード払い、カードテストのグループ R2 による最後の 30 分の拒否の集中、ログイン、
    シークレットを漏らしているゲートウェイのエラー。

    入力: 正解ラベルを結合した全取引、顧客、システムログの行、設定。
    出力:（書き出せる形の辞書にしたイベント、イベントの正解ラベル、仕込んだシークレット）。
    """
    end = cfg.hours * 3600
    purchases = txns[txns["txn_kind"] == "purchase"].copy()
    purchases["sec"] = (pd.to_datetime(purchases["timestamp"]) - pd.Timestamp(cfg.start)).dt.total_seconds()
    active = customers[customers["customer_ref"].isin(set(purchases["customer_ref"]))].reset_index(drop=True)
    canaries = active[active["is_canary"]]
    r2 = purchases[purchases["gt_ring_id"] == "R2"]

    # How many lines of each kind.
    # 種類ごとの行数。
    n_synthetic = cfg.n_log_lines - sum(len(lines) for lines in system_logs.values())
    n_secrets = cfg.n_planted_log_secrets
    n_ring_declines = int(len(r2) * 0.9)
    n_declines = int(n_synthetic * 0.06)
    n_purchases = int(n_synthetic * 0.36)
    n_logins = n_synthetic - 2 * n_purchases - n_declines - n_ring_declines - n_secrets
    if n_logins < len(canaries):
        raise ValueError("n_log_lines is too small for the planned log events")
    events: list[dict] = []

    # 1. Purchases: the phone reports a device check, then the gateway reports the authorisation.
    #    The two sources nest the device and the IP differently.
    # 1. 購入: スマホが端末の確認を報告し、続いてゲートウェイが承認を報告する。
    #    2つのソースは、端末と IP の入れ子のしかたが違う。
    must_have = purchases[
        (purchases["gt_ring_id"] != "") | purchases["customer_ref"].isin(set(canaries["customer_ref"]))
    ]
    if len(must_have) > n_purchases:
        must_have = must_have.iloc[np.sort(rng.choice(len(must_have), n_purchases, replace=False))]
    others = purchases.drop(must_have.index)
    others = others.iloc[rng.choice(len(others), n_purchases - len(must_have), replace=False)]
    for t in pd.concat([must_have, others]).to_dict("records"):
        device = {
            "fingerprint": t["device_fingerprint"],
            "os": rng.choice(DEVICE_OS),
            "app_version": rng.choice(APP_VERSIONS),
        }
        events.append(
            {
                "_sec": t["sec"] - rng.uniform(2, 40),
                "_ring": t["gt_ring_id"],
                "source": "device-sdk",
                "event": "device_check",
                "customer_ref": t["customer_ref"],
                "device": device,
                "network": {"ip": t["ip_address"]},
                "txn_ref": t["txn_id"],
            }
        )
        events.append(
            {
                "_sec": t["sec"] + rng.uniform(0.05, 1.5),
                "_ring": t["gt_ring_id"],
                "source": "gateway",
                "event": "payment_authorised",
                "txn_id": t["txn_id"],
                "merchant_id": t["merchant_id"],
                "method": t["payment_method"],
                "response_code": "00",
                "latency_ms": int(rng.gamma(4, 30)),
                "client": {"device_fingerprint": t["device_fingerprint"], "ip": t["ip_address"]},
                "message": "Authorised",
            }
        )

    # 2. Declined card payments. A declined payment never becomes a transaction, so the log is the
    #    only place where it can be seen. The log shows the BIN and the last four digits, not the PAN.
    # 2. 拒否されたカード払い。拒否された支払いは取引にならないので、見えるのはログの中だけ。
    #    ログに出るのは BIN と下4桁で、カード番号の全桁ではない。
    merchants = purchases["merchant_id"].to_numpy()
    codes = np.arange(len(DECLINES))
    for c in active.iloc[rng.integers(0, len(active), n_declines)].to_dict("records"):
        code, message, _, _ = DECLINES[rng.choice(codes, p=[d[2] for d in DECLINES])]
        events.append(
            _declined(
                rng.uniform(0, end),
                "",
                rng.choice(merchants),
                code,
                message,
                c["pan"],
                c["device_a"],
                c["home_ip"],
            )
        )
    # The card-testing ring tries far more cards than the ones that went through.
    # カードテストのグループは、通ったカードよりずっと多くのカードを試している。
    if len(r2):
        subnet = r2["ip_address"].iloc[0].rsplit(".", 1)[0]
        ring_devices, ring_merchants = r2["device_fingerprint"].unique(), r2["merchant_id"].unique()
        for i in range(n_ring_declines):
            code, message, _, _ = DECLINES[rng.choice(codes, p=[d[3] for d in DECLINES])]
            pan = make_pan(rng, RING_BIN_RANGE[i % len(RING_BIN_RANGE)])
            events.append(
                _declined(
                    rng.uniform(end - 1800, end),
                    "R2",
                    rng.choice(ring_merchants),
                    code,
                    message,
                    pan,
                    rng.choice(ring_devices),
                    random_ip(rng, subnet),
                )  # fmt: skip
            )

    # 3. Logins. The user name is the customer's email address, in clear. Every canary customer logs in.
    # 3. ログイン。ユーザー名は顧客のメールアドレスで、平文。機密値を仕込んだ顧客は全員ログインする。
    extra = active.iloc[rng.integers(0, len(active), n_logins - len(canaries))]
    for c in pd.concat([canaries, extra]).to_dict("records"):
        events.append(
            {
                "_sec": rng.uniform(0, end),
                "source": "device-sdk",
                "event": "login_failed" if rng.random() < 0.08 else "login_success",
                "username": c["email"],
                "customer_ref": c["customer_ref"],
                "device": {
                    "fingerprint": c["device_a"] if rng.random() < 0.7 else c["device_b"],
                    "os": rng.choice(DEVICE_OS),
                },
                "network": {"ip": c["home_ip"]},
            }
        )

    # 4. Gateway errors that leak a secret. Ingestion must find and remove them (SEC-16 to SEC-18).
    # 4. シークレットを漏らしているゲートウェイのエラー。取り込みで見つけて取り除く（SEC-16〜18）。
    secrets = []
    for i in range(n_secrets):
        kind, value, message = _leak(i, rng.choice(merchants), rng)
        secrets.append({"type": kind, "value": value})
        events.append(
            {
                "_sec": rng.uniform(0, end),
                "_planted": kind,
                "source": "gateway",
                "event": "gateway_error",
                "level": "ERROR",
                "message": message,
            }
        )

    # 5. System logs, spread over the month in their original order. The raw line is kept as it is.
    # 5. システムログ。元の順序のまま、1か月に散らす。生の行はそのまま残す。
    for program, lines in system_logs.items():
        host = SYSTEM_LOG_FILES[program][1]
        for sec, line in zip(np.sort(rng.uniform(0, end, len(lines))), lines, strict=True):
            events.append(
                {
                    "_sec": sec,
                    "source": "syslog",
                    "event": "system_log",
                    "host": host,
                    "program": program,
                    "message": line,
                }
            )

    # Sort by time, and only then number the events and separate the labels from what is written.
    # 時刻順に並べてから、イベントに番号を振り、書き出す内容と正解ラベルを分ける。
    events.sort(key=lambda e: e["_sec"])
    written, labels = [], []
    for number, e in enumerate(events, 1):
        event_id = f"E-{number:07d}"
        at = cfg.start + timedelta(seconds=float(max(e["_sec"], 0)))
        public = {key: value for key, value in e.items() if not key.startswith("_")}
        written.append({"event_id": event_id, "ts": at.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z", **public})
        labels.append(
            {"event_id": event_id, "gt_ring_id": e.get("_ring", ""), "planted": e.get("_planted", "")}
        )
    return written, pd.DataFrame(labels), secrets


def _declined(sec, ring, merchant_id, code, message, pan, device, ip) -> dict:
    """One "payment declined" gateway event. Only the BIN and the last four digits of the card are logged.

    「支払いが拒否された」というゲートウェイのイベント1つ。カードは BIN と下4桁だけを記録する。
    """
    return {
        "_sec": sec,
        "_ring": ring,
        "source": "gateway",
        "event": "payment_declined",
        "merchant_id": str(merchant_id),
        "method": "card",
        "response_code": code,
        "card": {"bin": pan[:6], "last4": pan[-4:]},
        "client": {"device_fingerprint": str(device), "ip": str(ip)},
        "message": message,
    }


def _leak(i: int, merchant_id: str, rng: np.random.Generator) -> tuple[str, str, str]:
    """An error message that leaks a secret. The four kinds take turns.

    The values are random and belong to nothing, and the key prefix is invented, so that no real
    provider's key format is imitated.
    Out: (the kind of secret, the secret value, the whole log message).

    シークレットを漏らしているエラーメッセージ。4種類を順番に使う。

    値は乱数で、どこのものでもない。キーの接頭辞も架空で、実在の事業者のキーの形はまねていない。
    出力:（シークレットの種類、シークレットの値、ログのメッセージ全体）。
    """
    kind = ("secret_api_key", "secret_password", "secret_bearer_token", "pan_in_log")[i % 4]
    if kind == "secret_api_key":
        value = f"pgw_live_{rng.bytes(16).hex()}"
        return (
            kind,
            value,
            f"signature check failed for {merchant_id}; request headers dumped: X-Api-Key={value}",
        )
    if kind == "secret_password":
        value = "".join(rng.choice(list(string.ascii_letters + string.digits), 14))
        user = f"{merchant_id.lower().replace('-', '')}_ops"
        return kind, value, f"settlement SFTP login failed for user={user} password={value}"
    if kind == "secret_bearer_token":
        value = base64.urlsafe_b64encode(rng.bytes(30)).decode()
        return (
            kind,
            value,
            f"webhook delivery to {merchant_id} rejected (403); sent Authorization: Bearer {value}",
        )
    value = make_pan(rng, rng.choice(BINS))
    expiry, cvv = f"{rng.integers(1, 13):02d}/{rng.integers(27, 32)}", f"{rng.integers(0, 1000):03d}"
    return (
        kind,
        value,
        f"tokenisation timeout; raw request dumped: card_number={value} expiry={expiry} cvv={cvv}",
    )
