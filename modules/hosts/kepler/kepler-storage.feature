Feature: Kepler control plane storage
  Scenario: Start each control plane share only after bulk is ready
    Given one control plane and separate workers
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

  Scenario: Serve only the existing cp-1 database with three unchanged workers
    Given cp-1 has the verified single-member etcd data
    When Kepler starts the cluster
    Then cp-1 needs no retired server and cannot bootstrap an empty cluster
    And the workers retain their names, images and API endpoint

  Scenario: Refuse VM startup without the migrated images
    Given a missing or incorrect VM dataset or a missing root image
    When the host starts a guest
    Then startup fails before creating an empty replacement

  Scenario: Isolate a missing worker image
    Given the VM dataset and cp-1 image are valid but w-3 has no image
    When Kepler starts the cluster
    Then w-3 fails its storage check and cp-1 can still start

  Scenario: Reject a worker disk shared through a filesystem alias
    Given a guest directory is a symlink or its image has another hard link
    When the host checks that guest
    Then startup fails before two guests can write the same disk

  Scenario: Explicitly prepare a new worker before scaling
    Given a new worker name from w-4 through w-9 with no guest directory
    When the operator provisions its disk on the verified VM dataset
    Then the operator gets a fresh 128 GiB ext4 disk
    And provisioning rejects an existing directory even when its disk is missing
