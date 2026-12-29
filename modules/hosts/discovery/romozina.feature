Feature: Romozina follows the reviewed Discovery configuration
  Scenario: Startup refuses a legacy credential
    Given a missing, mixed, overbroad or invalid render
    When the primary container starts
    Then startup waits for a dedicated Apollo-only credential

  Scenario: Reconcile rotations without restarting siblings
    Given a validated render and a running primary agent
    When only the credential changes
    Then recreate only the primary container and leave matching environments alone

  Scenario: Detect a broken gateway
    When the primary health timer runs
    Then check authorization, credential convergence, default model, heartbeat and both transports

  Scenario: A changed Vault configuration replaces the running process
    When the agent configuration changes
    Then restart Vault Agent in one transaction and verify its active configuration

  Scenario: Stage reviewed skills
    When a pinned private skills artifact is staged
    Then the primary agent mounts only the checked release read-only
