"""``referia serve`` refuses a network bind without authentication (CIP-0038)."""

import logging
import socket
from unittest.mock import patch

import pytest

from referia.cli import _is_loopback_host, main


def _resolves_to(*addresses):
    """Patch name lookup to return *addresses*."""
    infos = [
        (
            socket.AF_INET6 if ":" in address else socket.AF_INET,
            socket.SOCK_STREAM,
            6,
            "",
            (address, 0),
        )
        for address in addresses
    ]
    return patch("referia.cli.socket.getaddrinfo", return_value=infos)


@pytest.fixture
def study(tmp_path):
    """A serve root with one page, so that the app can be built."""
    (tmp_path / "01_turns.md").write_text(
        "---\nlayout: referia\npermalink: /01_turns/\n"
        "referia_config_version: 2\ntitle: Turns\n---\n",
        encoding="utf-8",
    )
    return tmp_path


def _serve(study, *options):
    main(["serve", "--root", str(study), "--urls", "permalink", *options])


@pytest.mark.parametrize("host", ["127.0.0.1", "127.0.0.2", "::1"])
def test_loopback_addresses_are_recognised(host):
    assert _is_loopback_host(host)


@pytest.mark.parametrize("host", ["", "0", "0.0.0.0", "::", "192.0.2.10", "2001:db8::1"])
def test_other_addresses_are_not_loopback(host):
    assert not _is_loopback_host(host)


def test_host_name_needs_every_address_to_be_loopback():
    with _resolves_to("127.0.0.1", "::1"):
        assert _is_loopback_host("localhost")
    with _resolves_to("127.0.0.1", "192.0.2.10"):
        assert not _is_loopback_host("workstation")


def test_unresolvable_host_name_is_not_loopback():
    with patch("referia.cli.socket.getaddrinfo", side_effect=socket.gaierror):
        assert not _is_loopback_host("nowhere.invalid")


@pytest.mark.parametrize("options", [[], ["--host", "127.0.0.1"]])
def test_loopback_serves_without_new_options(study, options, capsys):
    with patch("uvicorn.run") as run:
        _serve(study, *options)

    assert run.call_args.kwargs["host"] == "127.0.0.1"
    assert "warning" not in capsys.readouterr().err.lower()


@pytest.mark.parametrize("host", ["0.0.0.0", "", "192.0.2.10"])
def test_network_bind_is_refused_before_anything_loads(study, host, capsys):
    with patch("uvicorn.run") as run, patch("referia.web.app.create_app") as create:
        with pytest.raises(SystemExit) as exc_info:
            _serve(study, "--host", host)

    assert exc_info.value.code == 1
    run.assert_not_called()
    create.assert_not_called()
    err = capsys.readouterr().err
    assert "no authentication" in err
    assert "--insecure-no-auth" in err


def test_override_serves_and_warns(study, capsys, caplog):
    with patch("uvicorn.run") as run, caplog.at_level(logging.WARNING, "referia.cli"):
        _serve(study, "--host", "0.0.0.0", "--insecure-no-auth")

    assert run.call_args.kwargs["host"] == "0.0.0.0"
    assert "without authentication" in capsys.readouterr().err
    assert "without authentication" in caplog.text


def test_override_is_silent_on_loopback(study, capsys, caplog):
    with patch("uvicorn.run"), caplog.at_level(logging.WARNING, "referia.cli"):
        _serve(study, "--insecure-no-auth")

    assert "without authentication" not in capsys.readouterr().err + caplog.text
