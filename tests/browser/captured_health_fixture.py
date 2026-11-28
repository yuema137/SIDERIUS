"""Captured Health-label browser witness: real preparation/review, no candidate launch."""

import argparse
from pathlib import Path

import uvicorn

from tests.browser.reusable_candidate_fixture import setup
from tests.unit.tools.candidate_prepare.test_reusable_training import SETTINGS
from tools.candidate_console.app import create_app
from tools.candidate_console.models import ConsoleConfig
from tools.workflow_authoring import training


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("setup", "serve"))
    parser.add_argument("root", type=Path)
    parser.add_argument("--origin")
    parser.add_argument("--endpoint")
    parser.add_argument("--health-mode", choices=("observe_only", "blocking", "absent"))
    args = parser.parse_args()
    if args.action == "setup":
        if args.health_mode == "absent":
            SETTINGS["launch"].pop("healthgate_mode")
        else:
            SETTINGS["launch"]["healthgate_mode"] = args.health_mode
        setup(args.root, args.origin, args.endpoint, captures_count=1, training=True)
        return
    # Source-owner mutation, not a fake review response: real capture_facts must
    # obtain these labels and the real browser must display them without a JS map.
    training.POLICY_CHOICES = tuple(
        (name, label, explanation, tuple((value, f"Owner label: {value}") for value, _ in options))
        if name == "healthgate_mode"
        else (name, label, explanation, options)
        for name, label, explanation, options in training.POLICY_CHOICES
    )
    config = ConsoleConfig.model_validate_json((args.root / "console.json").read_bytes())
    uvicorn.run(
        create_app(config),
        host="127.0.0.1",
        port=config.port,
        proxy_headers=False,
        access_log=False,
        log_level="error",
    )


if __name__ == "__main__":
    main()
