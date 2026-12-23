Feature: Package the selected Nix GCC wrapper for native dependencies
  Scenario: A dependency uses cc or c++ through a Nix shell
    When the compiler wrapper selects a Nix GCC toolchain
    Then the worker receives the matching wrapper and its store closure
    And concurrent jobs can reuse the completed archive without storing credentials in it

  Scenario: A worker client has exited
    Given the previous daemon left its socket on disk
    When a native dependency is compiled again
    Then the restarted daemon loads the existing compiler archive

  Scenario: A profile link selects the compiler
    Given a profile links cc to the Nix GCC wrapper
    When the compiler client runs
    Then it uses the store toolchain and preserves the cc alias

  Scenario: The native daemon exits just before compilation
    When the compiling client must start a replacement daemon
    Then the client has a private archive override until it exits
    And the temporary configuration is removed on success or failure

  Scenario: The compiler closure cannot be packaged
    Given the selected compiler works locally
    When the store query fails after producing partial output
    Then the original compiler runs locally with the original arguments
    And no incomplete archive is published

  Scenario: A native dependency needs SDK headers
    Given a header is available only through a custom include path
    When Cargo invokes a native compiler
    Then the compiler runs locally with its header search order intact
