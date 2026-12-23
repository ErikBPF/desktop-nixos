"""Relay UniFi datagrams to a worker with a local Wazuh endpoint."""

import socket
import sys
import time


def make_forwarder(sender, workers):
    target = None
    refresh = 0
    retry_available = True

    def route(data, source):
        nonlocal target, refresh, retry_available
        if source != "192.168.10.1":
            return
        # Bound probe traffic during bursts. UDP may lose packets until the next check.
        if time.monotonic() >= refresh:
            previous = target
            target = None
            for worker in workers:
                try:
                    with socket.create_connection((worker, 30516), timeout=0.2):
                        target = worker
                        break
                except OSError:
                    continue
            if previous != target or not refresh:
                print("Syslog worker:", target or "none ready", flush=True)
            refresh = time.monotonic() + 3
        if target:
            try:
                sender.sendto(data, (target, 30515))
            except OSError as error:
                print(f"Syslog send to {target} failed: {error}", file=sys.stderr)
                target = None
                if retry_available:
                    refresh = 0
                    retry_available = False
            else:
                retry_available = True

    return route


if __name__ == "__main__":
    vip, bridge, *workers = sys.argv[1:]
    with socket.socket(type=socket.SOCK_DGRAM) as listener, socket.socket(type=socket.SOCK_DGRAM) as sender:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, b"enp5s0")
        listener.bind((vip, 5514))
        sender.bind((bridge, 0))
        route = make_forwarder(sender, workers)
        while True:
            data, (source, _) = listener.recvfrom(65535)
            route(data, source)
