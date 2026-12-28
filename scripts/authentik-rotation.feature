Feature: Authentik operator rotation preserves access
  Scenario: An occupied slot is never overwritten
    Given a config-manager token in one slot
    When another token is prepared and the operation is retried
    Then the old token is unchanged and the retry fails without issuing

  Scenario: Encrypted candidate survives a controlled cutover
    Given a synthetic encrypted store and mocked issuer
    When a candidate is staged
    Then the candidate round-trips and unrelated entries survive
    And a failed issuer leaves the previous file untouched
