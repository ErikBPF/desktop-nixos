Feature: Kepler guest capacity
  Scenario: Keep the existing worker identities at reduced capacity
    Given three control planes and three persistent workers
    When Kepler generates its microVM runners
    Then each worker has 3 vCPUs and 8192 MiB of RAM
    And each control plane retains 2 vCPUs and 3072 MiB of RAM

  Scenario: Prioritize the control plane under contention
    When the six guests compete for CPU
    Then control plane units have CPU weight 200 and worker units have weight 100
    And workers wait for cp-1 while control planes can start in parallel
