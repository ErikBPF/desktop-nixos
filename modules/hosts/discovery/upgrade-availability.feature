Feature: Scheduled Discovery upgrades
  Scenario: A successful warm survives the scheduled collection
    Given Orion built the Discovery system from the revision selected for upgrade
    When Orion collects unreferenced paths before the Discovery upgrade
    Then the system and its referenced firmware remain available on Orion
