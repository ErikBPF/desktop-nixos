{
  lib,
  ingressVip,
  controlPlanes,
  workers,
}: let
  servers = ips: port:
    lib.concatMapStringsSep "\n" (ip: "        server ${ip}:${toString port};") ips;
in ''
  upstream k3s-apiserver {
  ${servers controlPlanes 6443}
  }
  upstream k3s-ingress {
  ${servers workers 30444}
  }
  upstream k3s-wazuh-agent {
  ${servers workers 31514}
  }
  upstream k3s-wazuh-registration {
  ${servers workers 31515}
  }
  upstream k3s-wazuh-syslog {
  ${servers workers 30514}
  }
  # Listen on all interfaces so the endpoints answer on the LAN (.245/.250
  # aliases + private 10.250.0.1 registration) AND kepler's Tailscale IP —
  # discovery's SWAG is on a different physical LAN and reaches kepler only
  # over the tailnet (RFC §5.3 / 4d).
  server { listen 6443; proxy_pass k3s-apiserver; proxy_timeout 600s; }
  server { listen 443; proxy_pass k3s-ingress; proxy_timeout 600s; }
  server { listen ${ingressVip}:1514; proxy_pass k3s-wazuh-agent; proxy_timeout 600s; }
  server { listen ${ingressVip}:1515; proxy_pass k3s-wazuh-registration; proxy_timeout 600s; }
  server { listen ${ingressVip}:5514 udp; proxy_pass k3s-wazuh-syslog; proxy_responses 0; }
''
