Feature: Shared instructions across agent profiles

  Scenario: Claude imports the shared policy on activation
    Given a missing, empty or populated regular user instructions file
    When Home Manager activates twice
    Then activation adds the import only if absent and preserves the user's instructions
    And a dry run leaves the file unchanged
