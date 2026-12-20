## ADDED Requirements

### Requirement: Select source intervals
The skill SHALL prefer explicit intervals over uploader chapters and timestamped description lines and SHALL ignore viewer comments. Preserve the complete available outline with provenance, original links and marked estimated ends.

#### Scenario: Explicit boundaries
- **WHEN** 07:09–28:13 is requested with an internal gap in the outline
- **THEN** cover 1264 seconds including the gap and merge overlapping requests without duplicate text

#### Scenario: Topic
- **WHEN** multiple author headings match a topic
- **THEN** select all matches without a preview and report unmatched topics without silently transcribing the entire video

### Requirement: Speech quality
The skill SHALL evaluate Russian captions for coverage, language and coherence across the range and fall back to padded local recognition on uncertainty.

#### Scenario: Incorrect English captions
- **WHEN** Russian speech has incoherent English captions
- **THEN** recognize audio locally and trim word timestamps to original bounds in a single linked Markdown transcript

### Requirement: Exact cache
The skill SHALL reuse completed intervals by video ID and bounds unless explicitly refreshed.

#### Scenario: Repeat
- **WHEN** an unchanged range is requested again
- **THEN** skip media acquisition and recognition even if rendering or the model changed

#### Scenario: Partial overlap or failure
- **WHEN** a new range overlaps a cached result or recognition fails
- **THEN** process the new range in full and never commit an incomplete result

### Requirement: Portable configuration
The CLI SHALL use the same configuration precedence as Dion and require an absolute runtime.

#### Scenario: External installation
- **WHEN** a checkout contains no local configuration
- **THEN** use DION_SECRETARY_CONFIG or the user configuration and report missing setup before accessing the network
