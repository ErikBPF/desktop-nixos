Feature: Kepler OpenCode startup

  Scenario: The user manager starts while the fast pool is mounting
    Given both OpenCode projects and databases live on /fast
    When systemd starts Erik's user manager
    Then the manager requests fast.mount and waits for its job to finish
    And a failed mount does not prevent the manager from starting
