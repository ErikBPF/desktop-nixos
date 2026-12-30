Feature: Private Conduit delivery from Discovery

  Scenario: Reject unrelated subscription destinations
    When a client registers a URL outside the private ntfy UnifiedPush pattern
    Then reject it before storing or contacting that destination

  Scenario: Reject a stale or altered delivery destination
    Given a previously stored subscription
    When its endpoint is outside the same pattern
    Then send no request and disclose no publisher credential

  Scenario: Deliver privately after credential rotation
    Given a valid Android ntfy subscription and a dedicated read-only credential directory
    When OpenBao replaces the publisher password
    Then the next encrypted POST authenticates with the new password
    And no redirect is followed

  Scenario: Keep chat independent of push availability
    When the publisher credential is missing, malformed or too widely readable
    Then skip outbound push without exposing the credential
