Feature: Romozinha chat from the registered phone
  Scenario: Create a dedicated mobile credential
    Given a private single-field operator handoff
    When the seed recipe runs
    Then it creates only an absent mobile secret and verifies it
    And a different existing credential is never overwritten

  Scenario: Test the Responses API connection
    Given the registered phone presents its mobile bearer
    When Conduit requests capabilities and toolsets before model discovery
    Then the proxy forwards the exact GET paths without accepting queries or writes

  Scenario: Exchange credentials only for approved chat requests
    Given a mobile bearer distinct from the Hermes server key
    When the mobile proxy receives a discovery, response or run request
    Then it authenticates the bearer and sends only approved headers and the server key upstream
    And other routes, query strings and invalid credentials fail closed

  Scenario: Reject forged Tailscale sources before address translation
    When a non-Tailscale interface receives HTTPS for Discovery from a tailnet source
    Then the packet is dropped before Docker destination translation

  Scenario: Rotate the device credential independently
    When only the phone token changes
    Then the proxy refreshes without recreating Hermes
    And a changed Hermes API key triggers agent reconciliation before the proxy refresh

  Scenario: Isolate the credential exchange from other Docker clients
    When a bridge peer presents a valid phone bearer without the SWAG socket mount
    Then it cannot connect to the mobile gateway

  Scenario: Manage schedules from the registered phone
    Given the registered phone presents its mobile bearer
    When Conduit lists all jobs including disabled schedules or creates a job
    Then the proxy forwards the exact list query and collection POST
    And only canonical job IDs accept edits, deletion, pause, resume and run
    And extra queries, encoded actions and other methods fail closed

  Scenario: Reopen only conversations from the mobile instance
    Given the registered phone and the primary gateway have separate persistent homes
    When the phone creates a conversation and later fetches the list, details and messages
    Then only the mobile instance serves chat, runs, responses, history and push watches
    And a primary session ID cannot retrieve its metadata or messages
    And rename, fork and deletion remain unavailable

  Scenario: Preserve the shared Schedule screen
    When Conduit sends a permitted job request
    Then only the primary gateway receives it with the primary credential
    And mobile session headers are omitted
    And a proxy refresh during a mobile outage keeps schedules available and returns 503 for chat

  Scenario: Start only with the staged skill release
    When any required skill category or repository guidance is missing
    Then the mobile preflight fails before Docker can create empty source directories
