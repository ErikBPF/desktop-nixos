Feature: Worker selection
  Scenario: Follow local readiness
    Given a ready worker stops accepting the local readiness probe
    When the three-second readiness cache expires and a different worker becomes ready
    Then subsequent syslog goes to the new worker
    And no datagrams are forwarded after a check finds no ready worker
