"""Command line entry point for asyncio-ftp.

The CLI is how most people meet a protocol library, so it is part of the public surface and
gets the same typing and testing discipline as the rest of the package.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from urllib.parse import unquote, urlsplit

from . import tls
from .client import Client, NotSupportedError

USAGE = """\
Examples:
  asyncio-ftp ls ftp://ftp.example.org/pub/ -- list a directory with MLSD where offered
  asyncio-ftp ls ftps://ftp.example.org/ -- the same over explicit TLS (AUTH TLS)"""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="asyncio-ftp",
        description="FTP client on asyncio: control connection replies, passive-mode data connections, listings, restarts and TLS, with no third-party dependencies",
        epilog=USAGE,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command", required=True)
    ls = sub.add_parser("ls", help="list a directory")
    ls.add_argument("url", help="ftp:// or ftps:// URL of a directory")
    ls.add_argument("--user", default="anonymous")
    ls.add_argument("--password", default=None)
    ls.add_argument("--timeout", type=float, default=30.0)
    return parser


async def _ls(args: argparse.Namespace) -> int:
    url = urlsplit(args.url)
    if url.scheme not in ("ftp", "ftps") or not url.hostname:
        print("asyncio-ftp: expected an ftp:// or ftps:// URL", file=sys.stderr)
        return 2
    context = tls.default_context() if url.scheme == "ftps" else None
    path = unquote(url.path) or None
    async with Client(url.hostname, url.port or 21, tls=context, timeout=args.timeout) as client:
        await client.login(
            unquote(url.username) if url.username else args.user,
            unquote(url.password) if url.password else args.password,
        )
        try:
            for entry in await client.mlsd(path):
                print(
                    f"{entry.type or '?':5} {entry.size if entry.size is not None else '-':>12} {entry.name}"
                )
        except NotSupportedError:
            for line in await client.list_lines(path):
                print(line)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return asyncio.run(_ls(args))
    except Exception as error:
        print(f"asyncio-ftp: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
