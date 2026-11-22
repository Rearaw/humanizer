import argparse
import os

from pytyper import config
from pytyper.web import run


def main():
    parser = argparse.ArgumentParser(description="Code Typer web interface")
    parser.add_argument("--host", default="",
                        help="bind address (default: 0.0.0.0, or 127.0.0.1 with --local)")
    parser.add_argument("--port", type=int, default=5000, help="port (default: 5000)")
    parser.add_argument("--config", default=os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "pytyper", "config.json"),
        help="path to the JSON config file")
    parser.add_argument("--remote", action="store_true",
                        help="allow control from other devices on the LAN (default)")
    parser.add_argument("--local", action="store_true",
                        help="only listen on 127.0.0.1, no remote control")
    parser.add_argument("--token", default=os.environ.get("TYPER_TOKEN", ""),
                        help="access token for remote control (generated when omitted)")
    parser.add_argument("--no-firewall", action="store_true",
                        help="do not try to add the inbound firewall rule")
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser")
    args = parser.parse_args()

    config.load_config(args.config)
    run(host=args.host, port=args.port, open_browser=not args.no_browser,
        remote=not args.local, token=args.token, firewall=not args.no_firewall)


if __name__ == "__main__":
    main()
