"""Command-line entry point for privileged actions. Every command names the person who acts (--as).

    # sample question 5: "Place a payout hold on merchant M-20431" becomes a proposal, nothing more
    uv run python -m riskcopilot.actions propose payout_hold M-20431 --as u-analyst-1 \
        --reason "Refund rate above the review threshold; cause not yet known"

    uv run python -m riskcopilot.actions waiting --as u-approver1-1        # the approval queue
    uv run python -m riskcopilot.actions approve <action-id> --as u-approver1-1
    uv run python -m riskcopilot.actions reject  <action-id> --as u-approver1-1 --comment "..."
    uv run python -m riskcopilot.actions run     <action-id> --as u-analyst-1   # execute and verify
    uv run python -m riskcopilot.actions reverse <action-id> --as u-analyst-1 --reason "..."
    uv run python -m riskcopilot.actions show    <action-id> --as u-compliance-1

    propose also takes: refund <txn-id> --amount N, block_card <card-token>,
    block_account <customer-ref>, block_merchant <merchant-id>, representment <dispute-id>

There is no login yet (step 8): the command line trusts the name after --as. What the person may
do is still decided by their roles in the database, and every refusal is written to the audit log.

特権操作のコマンドラインの入口。どのコマンドも、行う人を --as で指定する。

ログインは、まだない（ステップ8）: コマンドラインは、--as のあとの名前を信用する。
それでも、その人に何ができるかは、データベースにある役割で決まり、断ったことはすべて監査ログに残る。
"""

import argparse
import logging
import sys
from decimal import Decimal

import psycopg

from riskcopilot.access.control import Access, AccessDenied
from riskcopilot.actions import proposals
from riskcopilot.actions.rules import ACTION_TYPES
from riskcopilot.actions.simulator import FAULTS, Simulator
from riskcopilot.actions.workflow import ActionFailed, Workflow
from riskcopilot.config import get_settings
from riskcopilot.db.connection import app_conninfo
from riskcopilot.disputes.deadlines import now_for
from riskcopilot.log_safety import install_log_redaction

logger = logging.getLogger("riskcopilot.actions")


def _parser() -> argparse.ArgumentParser:
    """The commands and their options. / コマンドと、そのオプション。"""
    parser = argparse.ArgumentParser(description="Privileged actions: propose, approve, execute, reverse.")
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name: str, text: str) -> argparse.ArgumentParser:
        """Add a command that names the acting person. / 行う人を指定するコマンドを1つ足す。"""
        added = commands.add_parser(name, help=text)
        added.add_argument("--as", dest="user", required=True, help="the person who acts, e.g. u-analyst-1")
        return added

    propose = command("propose", "propose an action; nothing is executed")
    propose.add_argument("action_type", choices=ACTION_TYPES)
    propose.add_argument("target", help="merchant ID, transaction ID, card token, customer or dispute ID")
    propose.add_argument("--reason", required=True)
    propose.add_argument("--amount", type=Decimal)
    propose.add_argument("--days", type=int)
    propose.add_argument("--evidence", nargs="*", default=[], help="references such as case:18321 ring:R-1")
    propose.add_argument("--case", type=int)
    propose.add_argument("--key", help="idempotency key: the same key returns the same proposal")
    for name, text in (("approve", "approve a proposed action"), ("reject", "reject a proposed action")):
        decide = command(name, text)
        decide.add_argument("action_id")
        decide.add_argument("--comment", default="")
    run = command("run", "execute an approved action in the simulator and verify the result")
    run.add_argument("action_id")
    run.add_argument("--fault", choices=FAULTS, help="make the simulator misbehave (for drills)")
    reverse = command("reverse", "propose to take back an executed action")
    reverse.add_argument("action_id")
    reverse.add_argument("--reason", required=True)
    command("show", "one action with its decisions").add_argument("action_id")
    command("waiting", "the approval queue of this approver")
    command("recent", "the latest actions")
    return parser


def main() -> int:
    """Read the options, run one command as the named person, commit. Returns 1 when it was refused.

    オプションを読み、指定された人としてコマンドを1つ実行し、確定する。断られたときは 1 を返す。
    """
    args = _parser().parse_args()
    install_log_redaction()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    settings = get_settings()
    conninfo = app_conninfo(settings)
    workflow = Workflow(Access(conninfo), Simulator(getattr(args, "fault", None)))
    with psycopg.connect(conninfo) as connection:
        try:
            if args.command == "propose":
                action = workflow.propose(
                    connection, args.user, args.action_type, args.target, args.reason, now=now_for(settings),
                    amount=args.amount, days=args.days, evidence=args.evidence, case_id=args.case,
                    idempotency_key=args.key,
                )  # fmt: skip
            elif args.command in ("approve", "reject"):
                approve = args.command == "approve"
                action = workflow.decide(connection, args.user, args.action_id, approve, args.comment)
            elif args.command == "run":
                action = workflow.execute(connection, args.user, args.action_id)
            elif args.command == "reverse":
                action = workflow.propose_reversal(connection, args.user, args.action_id, args.reason)
            elif args.command == "show":
                action = workflow.get(connection, args.user, args.action_id)
            else:
                listing = workflow.waiting_for if args.command == "waiting" else workflow.recent
                for action in listing(connection, args.user):
                    logger.info(
                        "%s  %-14s %-22s %-9s amount=%s by %s",
                        action["action_id"], action["action_type"], action["target"], action["status"],
                        action["amount"], action["requested_by"],
                    )  # fmt: skip
                return 0
        except AccessDenied as denied:
            logger.info("REFUSED: %s (written to the audit log)", denied.reason)
            return 1
        except ActionFailed as failed:
            logger.info("FAILED: %s The action keeps its status; run it again.", failed.reason)
            return 1
        except LookupError as missing:
            logger.info("NOT FOUND: %s", missing)
            return 1
        logger.info(proposals.describe(action))
        for decision in action.get("decisions", []):
            logger.info(
                "  decision: %s by %s (level %s) %s",
                decision["decision"], decision["approver"], decision["level"], decision["comment"],
            )  # fmt: skip
        for problem in action.get("verification_problems", []):
            logger.info("  NOT VERIFIED: %s", problem)
        if args.command == "propose" and action["status"] == "proposed":
            logger.info("Nothing was executed. The action waits for approval.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
