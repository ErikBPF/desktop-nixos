Feature: Kepler control plane storage
  Scenario: Start each control plane share only after bulk is ready
    Given three control planes and separate workers
    When systemd starts the snapshot shares
    Then each control plane requires the bulk mount and validates it before sharing
    And token provisioning does not create snapshot directories

  Scenario: Reject unsafe storage and detect hidden snapshot writes
    Given a missing, incorrect or redirected snapshot directory
    When Kepler prepares or checks a share
    Then it refuses unsafe creation and reports an unhealthy backing
    And only nonempty snapshots on the intended share count toward freshness

  Scenario: Measure each Kingston SSD even with historical warnings
    Given SMART reports host and NAND GiB, average erases and remaining life
    When Kepler collects the attributes
    Then it exports bytes, erase cycles and percent including zero
    And missing attributes never become healthy values

  Scenario: Replacing the snapshot base cannot redirect an export
    Given a validated control-plane directory pinned before virtiofsd starts
    When the owner of the bulk mount replaces the original snapshot tree
    Then the export still writes into the validated directory

  Scenario: Replacing the snapshot base before startup blocks the export
    Given a different private root-owned directory at the snapshot path on the same mount
    When a control plane share starts
    Then the service rejects the unexpected base identity without changing the directory
