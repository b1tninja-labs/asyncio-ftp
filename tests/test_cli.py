"""The command line, run against the local scripted server."""

from __future__ import annotations

import asyncio

import pytest

from asyncio_ftp.cli import main
from tests.fakeserver import FakeFTP, running


async def test_ls_prints_mlsd_entries(capsys):
    server = FakeFTP(mlsd_lines=["type=file;size=7; a.txt", "type=dir; sub"])
    async with running(server):
        code = await asyncio.to_thread(main, ["ls", f"ftp://guest@127.0.0.1:{server.port}/pub"])
    out = capsys.readouterr().out
    assert code == 0
    assert "a.txt" in out
    assert "sub" in out
    assert "MLSD /pub" in server.log


async def test_ls_falls_back_to_list_without_mlst(capsys):
    server = FakeFTP(features=["SIZE"], list_lines=["-rw-r--r-- 1 u g 3 Jan 1 old.txt"])
    async with running(server):
        code = await asyncio.to_thread(main, ["ls", f"ftp://guest@127.0.0.1:{server.port}/"])
    assert code == 0
    assert "old.txt" in capsys.readouterr().out


def test_ls_rejects_other_schemes(capsys):
    assert main(["ls", "http://example.org/"]) == 2
    assert "ftp://" in capsys.readouterr().err


def test_ls_reports_connection_failure(capsys):
    assert main(["ls", "ftp://127.0.0.1:1/", "--timeout", "2"]) == 1
    assert capsys.readouterr().err.startswith("asyncio-ftp:")


def test_a_command_is_required():
    with pytest.raises(SystemExit):
        main([])
