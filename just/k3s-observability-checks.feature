Feature: Validate the control-plane observations

  Scenario: A healthy reconciler cannot mask a failed K3s service
    Given a control plane has an active reconciler and an inactive K3s service
    When checking the guest over SSH with its verified host key
    Then verification fails

  Scenario: Reject duplicate targets
    Given Prometheus reports two copies of cp-1 as up
    When evaluating etcd targets
    Then verification fails because cp-1 must appear once
