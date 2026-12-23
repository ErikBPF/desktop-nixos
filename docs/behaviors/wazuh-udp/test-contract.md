# Kepler syslog

At 708043a6 nginx sends UDP to all workers. The accepted path separates syslog from TCP agent traffic. The Kepler module owns syslog.feature next to k3s-cluster.nix. The relay owns syslog-failover.feature next to _wazuh-syslog.py. Run pytest -q tests/kepler-wazuh-k8s tests/kepler-wazuh-firewall tests/wazuh-agent-canary for the evaluated host, sender filter and worker transitions. The Gherkin examples are drafts with separate executable checks.

## Results and limits, 2026-12-23

The host test rejected nginx's old UDP listener. A loopback check failed before the relay existed. Initial evaluation exposed a duplicate service declaration, corrected in the existing systemd service set. Independent review identified a send error that could terminate the relay. A failing socket test now passes with route invalidation. All 15 focused tests pass, including one and four worker configurations.

The evaluated ExecStart ran in a disposable network namespace with the LAN interface name and simulated worker sockets. A foreign sender was ignored. The original payload arrived from 10.250.0.1 on worker two, forwarding stopped with no reachable worker and resumed on worker three after the cache expired. TCP probes run on demand and cache results for three seconds. During that interval stale targets can drop packets. There is no spool. LAN IP filtering cannot authenticate a spoofed gateway on the same LAN.

Use the coordinated cutover in homelab-gitops docs/behaviors/wazuh-udp/test-contract.md. Deploying either side alone interrupts syslog. Live CEF decoding, warning rate and Orion reconnection remain unverified.

The Kepler dry build, lint, structure and docs checks passed. The host formatter flagged nine baseline files. Review confirmed that `nix develop -c just check-fast` passes with the CI toolchain, including formatting. No unrelated files were reformatted.

## PR 679 review

At f96f391 a fixed-clock burst of 100 datagrams caused 100 readiness probes when every UDP send failed. The relay now permits one immediate recheck per outage, then waits for the normal three-second interval. A successful send restores the retry. The regression test observed two probes during the burst, one at the next interval and renewed retry after recovery.
