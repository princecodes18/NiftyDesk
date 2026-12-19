"""Launch on loopback. Optional Dhan secrets stay in this server process."""

import argparse
import getpass
import os
import sys
import warnings

import uvicorn


def prompt_for_dhan():
    if not sys.stdin.isatty():
        raise ValueError("Run --dhan from a private interactive terminal with input masking.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            client = getpass.getpass("Dhan client ID (hidden): ").strip()
            token = getpass.getpass("Fresh Dhan access token (hidden): ").strip()
        except (getpass.GetPassWarning, EOFError, OSError) as exc:
            raise ValueError("Could not read hidden credentials in this terminal.") from exc
    if not client or not token or any(not 32 < ord(c) < 127 for c in client + token):
        raise ValueError("Supply both Dhan credentials without spaces or control characters.")
    os.environ.update(DHAN_CLIENT_ID=client, DHAN_ACCESS_TOKEN=token)


def main():
    parser = argparse.ArgumentParser(description="Start the NiftyDesk local dashboard")
    parser.add_argument("--port", default=4137, type=int, help="Loopback port (default 4137)")
    parser.add_argument(
        "--dhan", action="store_true", help="Privately prompt for fresh, session-only credentials"
    )
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Choose a port from 1 to 65535.")
    if args.dhan:
        try:
            prompt_for_dhan()
        except ValueError as exc:
            parser.error(str(exc))
    print(f"Open http://127.0.0.1:{args.port}/ in your browser. Press Ctrl+C to stop.", flush=True)
    uvicorn.run("niftydesk.app:app", host="127.0.0.1", port=args.port, access_log=False, workers=1)


if __name__ == "__main__":
    main()
