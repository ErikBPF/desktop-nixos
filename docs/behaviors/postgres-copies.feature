Feature: Recovery of Discovery PostgreSQL history
  Scenario: Seed a new repository and refresh without deleting history
    Given a complete PostgreSQL snapshot and an unrelated snapshot
    When the copy runs twice
    Then both targets retain one recoverable PostgreSQL snapshot and no unrelated content

  Scenario: Refuse unsafe storage or an unhealthy source
    When the target disk identity is wrong, the space reserve is exhausted or the dump is stale or shrunken
    Then the job fails without publishing a success metric

  Scenario: Verify the corpus in isolation
    When a PostgreSQL dump is streamed into a disposable database
    Then the restored spend log matches the dump row count and includes recent prompt and response pairs
