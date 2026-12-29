Feature: Refresh the Challenger cache independently
  # Regression coverage in tests/challenger-reader.py. No Gherkin runner.
  Scenario: Refresh the Challenger cache independently
    Given Challenger uses its dedicated login inputs
    When the export fails repeatedly
    Then retries increase from 30 seconds up to 15 minutes and preserve the cache
