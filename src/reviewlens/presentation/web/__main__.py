"""Loopback-only launcher; use a TLS reverse proxy for server access."""

import argparse
from pathlib import Path

import uvicorn

from reviewlens.presentation.web.app import create_app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path.cwd())
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error('port must be between 1024 and 65535')
    uvicorn.run(create_app(args.root), host='127.0.0.1', port=args.port,
                workers=1, access_log=False, proxy_headers=False)


if __name__ == '__main__':
    main()
