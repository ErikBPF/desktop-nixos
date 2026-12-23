from contextlib import nullcontext
import runpy
import socket
from pathlib import Path
from unittest.mock import Mock

import pytest


RELAY = Path(__file__).parents[2] / "modules/hosts/kepler/_wazuh-syslog.py"
make_forwarder = runpy.run_path(str(RELAY))["make_forwarder"]


def test_syslog_follows_local_readiness(monkeypatch):
    now = 0
    monkeypatch.setattr("time.monotonic", lambda: now)
    gateway = "192.168.10.1"
    workers = ["127.0.0.2", "127.0.0.3"]
    with (socket.socket(type=socket.SOCK_DGRAM) as first,
          socket.socket(type=socket.SOCK_DGRAM) as second,
          socket.socket(type=socket.SOCK_DGRAM) as sender):
        sender.bind(("127.0.0.1", 0))
        for sock, ip in zip((first, second), workers, strict=True):
            sock.bind((ip, 30515))
            sock.settimeout(0.1)
        route = make_forwarder(sender, workers)
        with socket.socket() as ready:
            ready.bind((workers[0], 30516))
            ready.listen()
            route(b"foreign", "192.168.10.2")
            route(b"CEF:original", gateway)
            assert first.recvfrom(65535) == (b"CEF:original", sender.getsockname())
        now += 3
        route(b"unavailable", gateway)
        with socket.socket() as ready:
            ready.bind((workers[1], 30516))
            ready.listen()
            now += 3
            route(b"moved", gateway)
            assert second.recv(65535) == b"moved"
        with pytest.raises(TimeoutError):
            first.recv(65535)


def test_send_error_invalidates_target(monkeypatch):
    connect = Mock(side_effect=[nullcontext(), OSError(), nullcontext()])
    monkeypatch.setattr(socket, "create_connection", connect)
    sender = Mock()
    sender.sendto.side_effect = [OSError("route lost"), None]
    route = make_forwarder(sender, ["127.0.0.2", "127.0.0.3"])
    route(b"lost", "192.168.10.1")
    route(b"next", "192.168.10.1")
    sender.sendto.assert_called_with(b"next", ("127.0.0.3", 30515))


def test_repeated_send_errors_bound_probes_until_success(monkeypatch):
    now = 0
    monkeypatch.setattr("time.monotonic", lambda: now)
    connect = Mock(side_effect=lambda *args, **kwargs: nullcontext())
    monkeypatch.setattr(socket, "create_connection", connect)
    sender = Mock()
    sender.sendto.side_effect = OSError("route lost")
    route = make_forwarder(sender, ["127.0.0.2"])

    for _ in range(100):
        route(b"burst", "192.168.10.1")
    assert connect.call_count == sender.sendto.call_count == 2

    now += 3
    route(b"still down", "192.168.10.1")
    route(b"backoff", "192.168.10.1")
    assert connect.call_count == sender.sendto.call_count == 3

    now += 3
    sender.sendto.side_effect = [None, OSError("new outage"), None]
    route(b"recovered", "192.168.10.1")
    route(b"lost", "192.168.10.1")
    route(b"retry", "192.168.10.1")
    assert connect.call_count == 5
    assert sender.sendto.call_count == 6
