Feature: Verify Hermes render metadata
  Scenario: Unchanged files can pass while unsafe renders fail
    Given unchanged Hermes credentials and a wiki key with the expected owners
    When the operator runs just verify-hermes-secret-renders
    Then old modification times alone do not fail the check
    And empty files, wrong permissions or inactive consumers fail the check
