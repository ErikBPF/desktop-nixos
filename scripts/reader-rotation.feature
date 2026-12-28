Feature: Prepare a reviewed reader cutover on a trusted single writer
  Scenario: Single generation survives retries
    Given the stored credential has at most ten days left
    When two attempts race on one controller
    Then only one encrypted replacement is staged and both generations remain valid

  Scenario: Uncertain issuance blocks replay
    Given issuance times out or encrypted persistence fails
    When the operator retries
    Then the original store remains intact and no second issuance is attempted

  Scenario: Bulk bootstrap refuses populated roles
    Given an existing Harbor SecretID
    When either bulk bootstrap is requested
    Then no issuance or destruction happens for the populated role
