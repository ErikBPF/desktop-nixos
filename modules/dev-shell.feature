Feature: Repository development shell
  Scenario: Enter the tooling environment without an implicit C compiler
    When a contributor enters the default development shell
    Then the repository tools and pre-commit installation hook remain available
    And the standard environment has no compiler
