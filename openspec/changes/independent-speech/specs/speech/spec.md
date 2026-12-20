## ADDED Requirements

### Requirement: Independent clients
Each client SHALL operate without the other client's source, environment or configuration.

#### Scenario: Captions only
- **WHEN** inspecting a video or using suitable captions or a cached range
- **THEN** YouTube requires no speech package, model or Dion configuration

#### Scenario: Optional recognition
- **WHEN** speech is required
- **THEN** use the configured local engine or report missing setup without downloading models

### Requirement: Shared offline tracks
The library SHALL accept labelled paths, a work directory and settings and return time-ordered speaker, text, start and end values in seconds.

#### Scenario: Restart
- **WHEN** resuming Whisper
- **THEN** check recording and model identity, preserve compatible progress and reject mismatches

#### Scenario: Independent installation
- **WHEN** each skill is installed alone with its declared dependencies
- **THEN** the same wheel supports Whisper and GigaAM, existing local assets and an optional custom GigaAM worker
