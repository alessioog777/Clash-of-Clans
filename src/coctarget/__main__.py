"""CLI entry point for ``python -m coctarget``."""

import argparse
import json
import sys
from collections.abc import Sequence

from coctarget.attack_side import SideConfig, choose_attack_side, load_buildings_json


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m coctarget", description="coctarget CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_side = sub.add_parser(
        "attack-side",
        help="Choose the best attack edge (sw/se/nw/ne) from detected enemy building positions.",
    )
    p_side.add_argument("file", help="Path to JSON file with enemy building positions.")
    p_side.add_argument(
        "--army",
        choices=("air", "ground"),
        default="air",
        help="Army type (default: air).",
    )
    p_side.add_argument(
        "--goal",
        choices=("stars", "loot"),
        default="stars",
        help="Attack goal (default: stars).",
    )
    p_side.add_argument("--json", action="store_true", dest="as_json", help="Output JSON.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "attack-side":
        try:
            buildings = load_buildings_json(args.file)
            cfg = SideConfig(army_type=args.army, goal=args.goal)
            decision = choose_attack_side(buildings, cfg)
        except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2

        if args.as_json:
            payload = {
                "side": decision.side,
                "order": list(decision.order),
                "scores": dict(decision.scores),
                "reason": decision.reason,
                "used_default": decision.used_default,
                "army_type": cfg.army_type,
                "goal": cfg.goal,
            }
            print(json.dumps(payload, indent=2, ensure_ascii=False))
        else:
            print(f"side: {decision.side} (used_default={decision.used_default})")
            print("scores:")
            for side in decision.order:
                print(f"  {side}: {decision.scores[side]:.2f}")
            print(f"reason: {decision.reason}")
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
