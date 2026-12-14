"""Verify and enable the optional renderer against a local workspace."""
import argparse
import json
from pathlib import Path

from sutramotion.services.ai_editor.hyperframes.runtime import capabilities, smoke_test


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("verify", "status"))
    parser.add_argument("--root", default=Path.cwd(), type=Path)
    args = parser.parse_args()
    try:
        result = smoke_test(args.root.resolve()) if args.command == "verify" else capabilities(args.root.resolve())
    except (OSError, RuntimeError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
