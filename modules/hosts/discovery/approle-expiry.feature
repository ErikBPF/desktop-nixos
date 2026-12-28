Feature: Discovery keeps expiry monitoring active
  Scenario: Renew the isolated observer before collection
    Given the reviewed collector and a dedicated observer credential
    When the persistent timer runs
    Then the service renews only its own token over loopback before polling
    And the bootstrap credential is never an input

  Scenario: Reject failed renewal before polling
    Given the observer is due to renew
    When OpenBao denies or redirects renewal
    Then collection stays blocked until the next successful renewal
