"""asyncio-ftp -- FTP and FTPS client on asyncio.

The standard library's ftplib blocks, and the asyncio answer, aioftp, is one implementation.
"""

from __future__ import annotations

from . import apps, cli, client, control, data, listing, reply, tls
from .client import Client, Download, NotSupportedError
from .control import FTPError, PermanentError, TransientError
from .data import parse_epsv, parse_pasv
from .listing import MlsdEntry, parse_mlsd_line
from .reply import Reply, ReplyError, parse_reply

__version__ = "0.1.0"

__all__ = [
    "Client",
    "Download",
    "FTPError",
    "MlsdEntry",
    "NotSupportedError",
    "PermanentError",
    "Reply",
    "ReplyError",
    "TransientError",
    "__version__",
    "apps",
    "cli",
    "client",
    "control",
    "data",
    "listing",
    "parse_epsv",
    "parse_mlsd_line",
    "parse_pasv",
    "parse_reply",
    "reply",
    "tls",
]
