Feature: Package the selected Nix GCC wrapper for native dependencies
  Scenario: A dependency uses cc or c++ through a Nix shell
    When the compiler wrapper selects a Nix GCC toolchain
    Then the worker receives the matching wrapper and its store closure
    And concurrent jobs can reuse the completed archive without storing credentials in it

  Scenario: A worker client has exited
    Given the previous daemon left its socket on disk
    When a native dependency is compiled again
    Then the restarted daemon loads the existing compiler archive
