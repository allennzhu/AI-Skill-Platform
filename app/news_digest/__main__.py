from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from app.news_digest.card import build_blue_header_card
from app.news_digest.config import load_settings
from app.news_digest.runner import run_digest


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Physical AI news digest to Feishu")
    parser.add_argument("--dry-run", action="store_true", help="build card, do not send")
    parser.add_argument("--force", action="store_true", help="do not skip when empty")
    parser.add_argument("--config", type=Path, default=None, help="path to news_digest.yaml")
    args = parser.parse_args(argv)

    try:
        settings = load_settings(args.config)
    except Exception as exc:  # noqa: BLE001
        logging.error("config error: %s", exc)
        return 1

    try:
        payload = run_digest(settings=settings, dry_run=args.dry_run, force=args.force)
    except Exception as exc:  # noqa: BLE001
        logging.error("run failed: %s", exc)
        return 2

    if payload is None:
        logging.info("skipped (empty)")
        return 0

    if args.dry_run:
        card = build_blue_header_card(payload)
        print(json.dumps(card, ensure_ascii=False, indent=2))
    else:
        logging.info("sent items=%s insight=%s", len(payload.items), bool(payload.insight))
    return 0


if __name__ == "__main__":
    sys.exit(main())
