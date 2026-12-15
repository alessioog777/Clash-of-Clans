"""One-time setup: create the dedicated LDPlayer instance for the bot.

Run by hand, once:  python scripts/create_instance.py --yes

It adds one new instance with the name from the configuration and sets its resolution.
No other instance is touched.
"""

import argparse
import sys
from pathlib import Path

from cocbot.config import load_config
from cocbot.errors import BotError
from cocbot.provision import create_instance, planned_commands


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--config", type=Path, metavar="PATH", help="override file merged over config/default.toml"
    )
    parser.add_argument("--yes", action="store_true", help="really create the instance")
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
        commands = planned_commands(config.emulator)
        if not args.yes:
            print("This would run:")
            for command in commands:
                print("  " + " ".join(command))
            print("Nothing was changed. Run again with --yes to create the instance.")
            return 1
        inst = create_instance(config.emulator)
    except BotError as exc:
        print(f"error: {' '.join(str(exc).split())}", file=sys.stderr)
        return exc.exit_code
    print(
        f"created instance {inst.name!r} (index {inst.index}), "
        f"{inst.width}x{inst.height} @ {inst.dpi} dpi"
    )
    print("Next: start it once, install the game in it, then run: cocbot doctor")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
