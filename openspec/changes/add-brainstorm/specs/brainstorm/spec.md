## ADDED Requirements

### Requirement: Capture milestones
The assistant SHALL separate user decisions from suggestions and maintain one entry per concept in the idea map.

#### Scenario: Alternatives remain open
- **WHEN** a team compares two designs without choosing one
- **THEN** the note records both options and a next question without marking either approved

#### Scenario: No durable change
- **WHEN** the user repeats an idea or asks for a one-off definition
- **THEN** the assistant leaves existing notes unchanged

### Requirement: Resume an idea
The assistant SHALL retrieve only relevant notes and preserve dated decisions.

#### Scenario: Revisit a decision
- **WHEN** a user revises an earlier choice
- **THEN** update the current choice, retain the previous one in history and reconcile the map

#### Scenario: Respect scope
- **WHEN** the user requests discussion without recording
- **THEN** do not write files or launch background work
