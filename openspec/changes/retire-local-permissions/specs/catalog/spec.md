## MODIFIED Requirements

### Requirement: Public skill catalog
The public catalog SHALL omit the machine-specific Local Permissions skill.

#### Scenario: Fresh checkout
- **WHEN** a user checks out the current branch
- **THEN** the README and tracked skill directories omit Local Permissions
- **AND** the dispatcher README contains the procedure and request examples
