Feature: Preserve user-managed instruction links

  Scenario: User-managed symlinks stay under user control
    Given a symlink at the user instructions path
    When Home Manager activates
    Then the link and its target remain unchanged
