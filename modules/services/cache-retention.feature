Feature: Nightly cache retention
  Scenario: A failed Discovery build preserves the last success
    Given a successful Discovery build is retained
    When the next Discovery build fails
    Then the previous result remains protected
    And the builder attempts later hosts and reports failure
