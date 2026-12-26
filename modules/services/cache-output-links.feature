Feature: Cache builder output links
  Scenario: Only Discovery gets a stable output link
    When the cache builder runs twice
    Then both Discovery builds use the same link under the service state directory
    And all other hosts build without output links
