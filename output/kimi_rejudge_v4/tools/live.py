"""Non-interactive entry: preflight the Moonshot identity, then rejudge both v4 batches."""
import os
import sys
import traceback

sys.dont_write_bytecode = True
from connection import preflight, status


def main():
    key = os.getenv("MOONSHOT_API_KEY")
    if not key:
        print("MOONSHOT_API_KEY not set", flush=True)
        return 1
    try:
        host = preflight(key)
    except Exception as exc:
        status("blocked", str(exc))
        print(str(exc), flush=True)
        return 1
    try:
        from run_kimi import rejudge
        rejudge(host, key)
    except Exception as exc:
        status("blocked", str(exc))
        traceback.print_exc()
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
