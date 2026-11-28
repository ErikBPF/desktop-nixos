Feature: Desktop windows attached to Kepler sessions
  Each application has its own desktop window and its matching Kepler tmux session.

  Scenario: Create independent default windows
    Given Kepler's tmux server and its project directories are available
    When recovery initializes the desktop
    Then workspace 2 has eight single-window w1 through w8 entries
    And workspace 7 has eight single-window l1 through l8 entries
    And each window attaches to the Kepler session of the same name
    And workspaces 3 and 8 open nothing
    And w1 through w8 start in the dataplatform compute directory
    And l1 through l8 start in the homelab compute directory

  Scenario: Attach Kepler sessions by name
    Given Kepler's tmux server is running
    When the w1 or l1 alias is invoked
    Then the matching Kepler session is attached
    And a missing session is created once in its project compute directory

  Scenario: Persist sessions across a reboot
    Given Kepler holds user work in its named sessions
    When Kepler restarts
    Then the existing Kepler snapshot restore and boot-default seeding apply
    And the desktop windows attach the restored sessions

  Scenario: Preserve existing work
    Given a Kepler session already exists with user changes
    When a window or alias attaches it
    Then the session's processes and layout are preserved
    And no commands are replayed into its panes

  Scenario: Keep the local desktop independent
    Given the pre-change local tmux server is still running
    When the remote-attach configuration is activated
    Then the local server keeps its panes as a not-started migration unit
    And no window or alias requires that local server
    And closing a window does not terminate the Kepler session

  Scenario: Wait for Kepler restore before creating sessions
    Given Kepler's boot defaults service is queued or still restoring its snapshot
    When a desktop window starts
    Then it waits through the queued and activating states
    And it fails promptly when the service fails
    And it checks the project directory only after the defaults are ready
    And it starts the managed service even when the socket already responds
    And a failed or still-running start is reported before any session is created
    And it uses only the managed tmux server, never starting a second one

  Scenario: Route new terminal applications
    When shell, Neovim, or Yazi is launched through a desktop shortcut
    Then workspaces 2 through 4 use the local dataplatform directory
    And workspaces 5 through 12 use the local homelab directory
    And other workspaces retain their previous behavior
    And mapped Yazi launches ignore the global saved directory

  Scenario: Recover windows without duplicates
    Given some or all default windows are already open
    When login or Super+Shift+R requests recovery repeatedly or concurrently
    Then existing window identities remain unchanged
    And missing windows attach to their named Kepler sessions

  Scenario: Preserve deployed Herdr work during the correction
    Given the previous four Herdr backends are running
    When the remote-attach configuration is activated
    Then the old Herdr attachment windows may close
    But the old Herdr backend processes are not stopped
    And other hosts and the default tmux socket are unchanged
