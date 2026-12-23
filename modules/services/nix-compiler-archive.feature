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

  Scenario: The project pins its build timestamp
    Given SOURCE_DATE_EPOCH selects a reproducible timestamp
    When a native compiler expands __DATE__ and __TIME__
    Then the local compiler receives the original epoch

  Scenario: Explicit offload selects the project's native driver
    Given a build script selects a compiler for its target and an SDK include path
    When Cargo runs through explicit offload
    Then the selected driver and SDK path reach the build script
    And compiler-selection variables are excluded from the worker environment

  Scenario: Explicit offload filters unrelated native settings
    Given the shell defines CC_local_note and both forms of a known Rust target override
    When explicit offload starts Cargo
    Then Cargo receives both target overrides without the unrelated note

  Scenario: Rust target discovery fails
    Given explicit offload needs to validate target-specific compiler overrides
    When the selected compiler cannot report its target list
    Then offload reports the failure before starting Cargo

  Scenario: A shell selects Nix compiler inputs
    When explicit offload runs a local native driver
    Then it receives the Nix compiler and linker flags without unrelated shell settings

  Scenario: A shell excludes files from personal archives
    When the compiler wrapper packages GCC
    Then the compiler archive includes the closure regardless of inherited tar exclusions

  Scenario: A compiler alias selects a different store driver
    Given a project links cc to the store's g++ driver
    When the project invokes cc
    Then the original alias runs locally without packaging a different compiler

  Scenario: A Nix shell specifies native hardening
    Given the shell requests a stack protector or disables a hardening flag
    When ordinary Cargo or explicit offload runs the native compiler
    Then the original compiler applies the policy locally
    And its stack protection matches direct GCC

  Scenario: Nix supplies additional compiler or linker settings
    Given a library is available only through NIX_CFLAGS_LINK or NIX_LDFLAGS_BEFORE
    When ordinary Cargo or explicit offload links a program
    Then the original compiler links locally with the Nix settings intact

  Scenario: A dependency uses quoted compiler flags
    Given cc-rs shell parsing is enabled for a quoted SDK path containing spaces
    When explicit offload starts Cargo
    Then cc-rs receives the parsing mode and original flags without unrelated CC variables
