## ADDED Requirements

### Requirement: Parent onboarding
The agent SHALL use the existing browser session and leave credential management to the parent.

#### Scenario: Login required
- **WHEN** the diary requires authentication
- **THEN** pause for manual login on the site, recheck the selected profile and never create an empty report for blocked access

#### Scenario: Explicit next week
- **WHEN** a parent requests next week on Sunday 2026-12-27 in Moscow
- **THEN** check due dates from 2026-12-28 through 2027-01-03 inclusive

### Requirement: Safe reporting
The exporter SHALL render the published fictional example reproducibly apart from collection time.

#### Scenario: Partial report
- **WHEN** an existing full report requires a separate partial file
- **THEN** verify the child for both paths and preserve foreign files

#### Scenario: Unverified content
- **WHEN** the report is incomplete despite seven dates, or contains Markdown image syntax
- **THEN** explain the incomplete status and render embedded images as inert text
