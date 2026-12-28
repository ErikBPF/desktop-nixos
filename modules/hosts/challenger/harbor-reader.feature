Feature: Challenger uses an independent pull-only Harbor identity
  Scenario: Challenger reads its own registry credential
    Given the dedicated Challenger AppRole is enrolled
    When the Challenger NixOS configuration is evaluated
    Then both AppRole file bindings and the Harbor data path select Challenger
    And the other three Harbor consumers keep their own identities
    And the dedicated RoleID and SecretID exist as encrypted strings
