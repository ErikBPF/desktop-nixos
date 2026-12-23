Feature: Cargo distributes eligible builds on enrolled Kepler
  Scenario: A regular build can use both workers
    Given a provisioned Kepler login
    When a project invokes Cargo without a subcommand wrapper
    Then its compiler wrapper selects the distributed pool with four jobs and incremental mode off
    And Cargo metadata survives without forwarding arbitrary login variables

  Scenario: A project needs a local-only build
    When the caller clears RUSTC_WRAPPER for Cargo
    Then neither compiler workers nor the shared compiler cache receive the build

  Scenario: A session has no distributed credentials
    When Cargo invokes the default compiler wrapper
    Then the compiler runs locally
    But explicit cargo offload still rejects the missing credentials

  Scenario: Cargo exports a build-script setting
    Given a build script emits a rustc-env directive
    When Cargo compiles the dependent Rust target
    Then it keeps the compilation local and preserves the generated setting

  Scenario: A workspace wrapper invokes rustc
    Given Cargo passes a workspace wrapper before rustc
    When a build script supplies a generated setting
    Then the wrapper chain runs locally with the setting intact

  Scenario: An integration test disables the Rust test harness
    Given Cargo supplies the path to a package binary without the --test flag
    When the test reads that path at compile time
    Then the local compiler receives the binary path unchanged

  Scenario: A library-only integration target disables the test harness
    Given Cargo supplies a test temporary directory without package binary paths
    When the integration target reads its temporary directory at compile time
    Then it compiles locally with the original directory

  Scenario: A project selects a nondefault rustup toolchain
    Given rustc is a rustup proxy with a custom rustup home
    When Cargo builds with a selected toolchain
    Then rustup resolves the selected compiler before environment filtering
    And explicit cargo offload retains the same selection

  Scenario: A project selects an unfamiliar compiler
    Given a renamed Rust compiler needs a generated build setting
    When Cargo invokes the compiler
    Then the original command runs locally with its environment intact

  Scenario: A Rust binary links against a private library directory
    Given LIBRARY_PATH is the only search path containing the library
    When Rust links the executable
    Then the local compiler retains the original library path

  Scenario: Cargo supplies build settings without a build script report
    Given OUT_DIR is set and the build output cannot be inspected
    When rustc reads an overridden setting
    Then it receives the original environment locally

  Scenario: A project selects Rust feature policy explicitly
    Given RUSTC_BOOTSTRAP is set
    When ordinary Cargo or explicit offload invokes rustc
    Then the compiler runs locally with the requested policy intact
