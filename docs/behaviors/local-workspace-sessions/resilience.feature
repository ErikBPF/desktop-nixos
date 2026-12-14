Feature: Develop on either laptop when services are unavailable
  Scenario: Activate without GitHub
    Given the system closure contains the pinned Ponytail plugin
    When Codex activation runs twice without a network
    Then the plugin is available at the pinned version
    And unrelated user configuration is preserved

  Scenario: Restore the complete desktop at login
    Given both project workspaces are empty
    When desktop recovery starts
    Then all eight work windows and eight homelab windows open without visiting those workspaces
    And focus returns to the original window
    And repeating recovery leaves existing windows in place

  Scenario: Choose local development without Kepler
    Given the laptop has independent local project checkouts and Kepler is unavailable
    When I explicitly choose local recovery
    Then missing windows use matching local project sessions
    And existing windows and remote sessions are left alone
    And local windows identify the laptop and use a separate tmux server

  Scenario: Missing fallback checkout
    Given a local project directory is missing
    When I request local recovery
    Then the error names the missing directory without creating it
    And that absence does not prevent remote use

  Scenario: Replace a failed URL marketplace
    Given the old Ponytail marketplace is registered but its download failed
    When Codex activation runs offline
    Then it installs from the pinned local copy and preserves unrelated settings

  Scenario: Do not silently switch writers
    Given I requested a Kepler session
    When SSH fails
    Then no local project session is started automatically
    And I can explicitly retry remote recovery or request local recovery

  Scenario: Avoid redundant work while restoring the grid
    Given each new window appears immediately
    When both grids open
    Then the launcher uses fewer than the previous 68 helper calls
    And each workspace has eight equally sized windows

  Scenario: Prepare missing local checkouts explicitly
    Given both Documents repositories have commits
    When I run desktop-workspaces prepare-local twice
    Then existing Projects checkouts remain untouched
    And new copies contain only committed content and have no remote
    And desktop-workspaces check-local reports their revision and working tree state

  Scenario: Reject a fallback worktree outside Projects
    Given I linked a worktree from a local fallback checkout into another directory
    When I run ol or ow there
    Then the wrapper refuses before starting or authenticating to either backend

  Scenario: Start a laptop backend on demand
    Given I enabled onDemandBackends on one graphical client
    When I run ow in the dataplatform project
    Then only the dataplatform service is requested and verified before connecting
    And Kepler keeps both persistent services without the graphical launcher or window units
