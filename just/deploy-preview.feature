Feature: Deployment previews
  Scenario: Compare the selected host after dry activation
    Given the checkout changes during dry activation
    When either deployment preview succeeds
    Then compare its running system with the candidate from the original snapshot on the same SSH endpoint
    And use nvd when available or the built-in Nix comparison otherwise
  Scenario: Stop on failure
    When the dry activation fails
    Then no comparison runs
