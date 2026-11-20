import sys

from .errors import FreeBoardError
from .run import run


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    if len(argv) != 1 or argv[0] in ("-h", "--help"):
        print("Usage: python -m freeboard_flood CONFIG.json")
        return 2
    try:
        result = run(argv[0])
    except FreeBoardError as exc:
        print(f"ERROR: {exc}")
        return 1
    print()
    print(result["summary"].to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
