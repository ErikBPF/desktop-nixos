Feature: Kepler SSH identity selection
  Scenario: Avoid failed RSA attempts on Orion
    When the Kepler operator connects to Orion by alias, LAN IP or tailnet IP
    Then OpenSSH selects only the operator Ed25519 identity on port 2222
    And the builder and work GitHub aliases keep their own identities
