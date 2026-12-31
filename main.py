"""Command line entry point. Run `python main.py --help` for options."""

import argparse
import json
import sys
from pathlib import Path

from advisor.app import build_orchestrator
from advisor.errors import ToolError
from advisor.logs import configure_logging
from advisor.report import format_report
from advisor.review import ConsoleReviewer, DeferredReviewer
from advisor.tools.client_data import read_client_records

ROOT = Path(__file__).resolve().parent


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Wealth Advisor Assistant")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--client", metavar="ID", help="review one client, e.g. C001")
    target.add_argument("--all", action="store_true", help="review every client")
    parser.add_argument("--no-input", action="store_true",
                        help="never prompt; leave reviews pending")
    parser.add_argument("--crm-mode", choices=("ok", "flaky", "down"), default="ok",
                        help="simulate CRM behaviour (default: ok)")
    parser.add_argument("--clients-file", type=Path, default=ROOT / "data" / "clients.json")
    parser.add_argument("--crm-file", type=Path, default=ROOT / "data" / "crm.json")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "output",
                        help="where reports, logs and memory are written")
    parser.add_argument("--verbose", action="store_true", help="show the execution flow")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    configure_logging(args.output_dir / "advisor.log.jsonl", args.verbose)

    if args.all:
        try:
            records = read_client_records(args.clients_file)
        except ToolError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        client_ids = [r["client_id"] for r in records if isinstance(r.get("client_id"), str)]
    else:
        client_ids = [args.client]

    interactive = sys.stdin.isatty() and not args.no_input
    orchestrator = build_orchestrator(
        clients_file=args.clients_file,
        crm_file=args.crm_file,
        memory_file=args.output_dir / "memory.json",
        reviewer=ConsoleReviewer() if interactive else DeferredReviewer(),
        crm_mode=args.crm_mode,
    )

    reports = [orchestrator.run(client_id) for client_id in client_ids]
    for report in reports:
        print(format_report(report))

    report_file = args.output_dir / "report.json"
    report_file.write_text(json.dumps(reports, indent=2) + "\n", encoding="utf-8")
    print(f"\nFull report: {report_file}")
    return 1 if any(report["error"] for report in reports) else 0


if __name__ == "__main__":
    sys.exit(main())
