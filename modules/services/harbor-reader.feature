Feature: Podman discovers its managed Harbor reader
  Scenario: A user runtime directory is recreated
    Given a Podman host uses the managed Harbor reader
    When the user manager starts with a fresh runtime directory
    Then user tmpfiles links containers/auth.json to the managed reader
    And an existing user auth file is preserved
