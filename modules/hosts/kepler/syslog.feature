Feature: Kepler appliance ingress
  Scenario: Forward only gateway datagrams
    Given the LAN gateway sends a datagram to the syslog VIP
    When a worker is ready
    Then it receives the original bytes from the Kepler bridge address
    And traffic from other senders is ignored
