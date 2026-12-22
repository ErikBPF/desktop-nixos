Feature: Coordinate work across OpenCode sessions

  Scenario: A workspace routes repository work through a coordinator
    Given a generated homelab or dataplatform backend
    When the primary agent receives a repository change
    Then its instructions delegate the work to L2 through dispatch_slice
    And L2 coordinates the behavior contract and assigns execution and fresh review to L3
    And L1 evaluates the returned evidence before reporting completion

  Scenario: A dispatcher reconnects to an existing job
    Given L1 has the session ID of an unfinished slice
    When the dispatcher reconnects
    Then it checks slice_status before dispatching replacement work
    And an idle session alone does not establish acceptance
