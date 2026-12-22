Feature: Verify the homelab control plane from the operator host

  Scenario: Use the established cluster context
    Given the homelab context exists
    When the operator runs just verify-k3s-observability
    Then it queries Prometheus through homelab without executing commands in the container

  Scenario: Use the dedicated LAN context
    Given homelab is absent and the dedicated homelab-lan configuration exists
    When the operator runs just verify-k3s-observability
    Then it uses homelab-lan without changing the operator's default context
