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

  Scenario: Publish one approved reader change
    Given a clean trusted writer at the published main revision
    When the operator approves the named reader and supplies its scoped issuer
    Then a pull request contains only that reader's encrypted replacement
    And refusal, stale source or an unexpected diff cannot publish
    And a publication failure never retries issuance
