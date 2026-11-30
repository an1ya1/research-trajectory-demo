"""Run the frozen judge-only requests under the supplied Moonshot platform identity."""
import getpass, os, sys, traceback
sys.dont_write_bytecode=True
from connection import preflight, status

def main():
    key=os.getenv("MOONSHOT_API_KEY") or getpass.getpass("Moonshot API key (hidden): ")
    try:
        host=preflight(key)
    except Exception as exc:
        status("blocked",str(exc))
        print(str(exc),flush=True)
        return 1
    print("Ready (judge / quit)",flush=True)
    while True:
        action=input().strip()
        if action=="quit": return 0
        if action=="judge":
            try:
                from run_kimi import rejudge
                rejudge(host,key)
            except Exception as exc:
                status("blocked",str(exc))
                traceback.print_exc()
            print("Ready (judge / quit)",flush=True)

if __name__=="__main__": raise SystemExit(main())
