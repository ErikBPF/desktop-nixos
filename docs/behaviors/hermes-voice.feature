Feature: Private speech processing for Romozina
  Scenario: Portuguese voice note
    Given the primary Hermes gateway has no network access to speech providers
    When it transcribes a short spoken Portuguese reminder
    Then the transcript preserves the day and the subject
    And a spoken reply can be synthesized locally

  Scenario: Unusable audio
    When an attachment is invalid or exceeds the recognition window
    Then no partial transcript is passed to the agent

  Scenario: Native replies on Discord and Telegram
    When either adapter receives a voice note
    Then spoken replies are enabled by default
    And text messages stay text
    And the chat can turn speech off
