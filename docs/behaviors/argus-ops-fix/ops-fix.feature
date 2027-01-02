Feature: Owner decisions for bounded Argus fixes
  # Binding: python3 modules/services/ops-fix/selftest.py
  # Binding: python3 modules/hosts/discovery/hermes-plugins/ops-fix/selftest.py

  # Binding: bash tests/hermes-healthchecks/argus-decisions.sh

  Scenario: A repeated unhealthy Discovery Prowlarr incident needs owner approval
    Given the alert ledger says the episode is a repeat
    And the payload names prowlarr
    When Argus calls ops_fix restart_container prowlarr
    Then only the original incident thread receives a decision
    And ntfy offers a link without a decision credential
    When the owner approves once before expiry and the container is still unhealthy
    Then the runner executes docker restart prowlarr once and audits the result
    And a second call within 30 minutes is refused

  Scenario: A non-allowlisted target is refused without execution
    When Argus calls ops_fix restart_container hermes-argus
    Then the runner refuses the request
    And nothing is restarted

  Scenario: An unsupported action is refused by the tool
    When Argus calls ops_fix shell anything
    Then the tool returns an error result
    And the runner is never contacted

  Scenario: A missing runner does not break the turn
    Given the runner socket is absent
    When Argus calls ops_fix status prowlarr
    Then the tool returns an error result
    And the reply is still delivered

  Scenario: The tool surface stays narrow
    Then the Discord toolset is exactly ops_fix
    And the webhook toolset is empty
    And no terminal or file tool is exposed

  Scenario: Refuse or diagnose without granting a restart
    Given an active proposal in its incident thread
    When Erik refuses or requests a diagnosis
    Then refusal consumes the proposal without a restart
    And diagnosis checks status only

  Scenario: Reject invalid or stale decisions
    Given an owner decision is pending
    When an unrelated user, bot, thread or message submits a decision
    Then the approval stays pending
    And duplicate, expired or recovered approvals never restart the container

  Scenario: Keep Discord useful when private push fails
    When the dedicated notification publisher is unavailable
    Then the owner can still decide in the original Discord thread
