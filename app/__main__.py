"""Command line: `python -m app [run|check|test]`."""

from __future__ import annotations

import argparse
import logging
import sys

import docker
from docker.errors import DockerException

from .config import Config, ConfigError
from .notify import NotifyError, TelegramNotifier
from .service import run_check, serve
from .state import StateStore


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="containeer",
        description="Lightweight Docker watcher: reports new, missing and crash-looping containers.",
    )
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("run", help="run continuously (default)")
    check = sub.add_parser("check", help="run one check now and exit")
    check.add_argument(
        "--dry-run",
        action="store_true",
        help="print the message instead of sending it, and do not save anything",
    )
    sub.add_parser("test", help="send a test message to Telegram and exit")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        stream=sys.stdout,
    )
    logging.getLogger("urllib3").setLevel(logging.WARNING)

    try:
        cfg = Config.from_env()
        command = args.command or "run"

        if command == "run":
            serve(cfg)
        elif command == "test":
            cfg.require_telegram()
            TelegramNotifier(cfg).send("<b>containeer</b>\nTest message: delivery works.")
            print("test message sent")
        else:  # check
            if not args.dry_run:
                cfg.require_telegram()
            client = docker.from_env()
            store = StateStore(cfg.state_path)
            notifier = None if args.dry_run else TelegramNotifier(cfg)
            text = run_check(client, cfg, store, notifier, dry_run=args.dry_run)
            print(text if text else "no changes")
    except ConfigError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return 2
    except NotifyError as exc:
        print(f"delivery failed: {exc}", file=sys.stderr)
        return 1
    except DockerException as exc:
        # The text of these errors can be several lines of connection internals.
        print(f"cannot reach Docker: {' '.join(str(exc).split())[:300]}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
