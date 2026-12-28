Feature: Kepler relay retirement

  Scenario: Do not generate a service for the retired relay
    Given the Kepler Compose stack list
    When the user services are generated
    Then podman-compose-buzz.service is absent

  Scenario: Close the retired relay port
    Given the Kepler Tailscale firewall
    When evaluating its inbound TCP ports
    Then port 3000 is absent
    And the PostgreSQL exporter remains allowed
    And inference ports 8085, 8087, 8088, 9000, 9001 and 11560 are absent
