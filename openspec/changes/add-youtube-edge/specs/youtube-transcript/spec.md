## ADDED Requirements

### Requirement: Headless Edge by default
Run all isolated Edge sessions headless and muted, including inspection, frames, audio and retries. Only an explicit --edge --show-edge request may launch a visible diagnostic window. Never change visibility automatically, including after an error.

#### Scenario: Background playback
- **WHEN** recording two overlapping 36-second blocks at 2×
- **THEN** verify non-silent audio, original frame times and overlap. Preserve the visibility choice on technical retries and stop on access checks.

### Requirement: Silent recording window
The skill SHALL mute speaker output at launch for its isolated Edge instance, including startup, without changing media stream volume, personal browser sessions or OS audio settings.

#### Scenario: Capture while silent
- **WHEN** recording at 1× or 2× in the dedicated window
- **THEN** launch with --mute-audio, retain the recorded player's test tones and exclude unrelated audio

### Requirement: Stable audio startup
Each audio block SHALL use a fresh Edge InPrivate window and wait for 2.5 seconds of continuous playback at the requested rate before seeking back to the original start within 50 ms. Exclude warm-up from audio and images. For very short media use the available playback time. Metadata and frames-only passes SHALL skip warm-up.

#### Scenario: Late dialogs and interruptions
- **WHEN** a recognized prompt, pause, seek or buffering interrupts startup
- **THEN** reset the stability timer, bound startup time, and retain all source, ad and access checks. Fail closed on unexpected prompts. Test two overlapping 36-second blocks at 2×.

### Requirement: Resumable Edge transcription
The CLI SHALL support a single --edge --auto job, retaining the existing CLI. Capture up to 36 seconds with two seconds of overlap on the original timeline, assemble audio before local ASR, and emit Markdown and a compact summary pointing to detailed diagnostics. Use the existing pre-PNG selector only for requested illustrations. Cache verified checkpoints separately by source, interval, settings, version and requested speed. Record actual speeds.

#### Scenario: Recover or stop
- **WHEN** a 90 second video is requested
- **THEN** capture 0–36, 34–70 and 68–90. Retry only an interrupted or lost audio block once at 1×. Never retry access gates, ads, unknown failures or uncertain sources. Resume verified work after restart.

#### Scenario: Verify and reuse
- **WHEN** a checkpoint has changed or a different speed is requested
- **THEN** reject the mismatched checkpoint. Verify coverage and original timestamps. Report fallback and suspicious gaps. Reuse valid speech without ASR on repeat and avoid reopening Edge for a completed text job.

### Requirement: Offline visual classification
After visual selection the skill SHALL rank locally available PNGs using local geometry and OCR, preserving every image and its time, repeats, name and digest. Provide table, diagram, review or skip with evidence. Skip is advisory. Keep zoomed, scrolled and mixed views separate. No downloads, network OCR, automatic installs or new requirements on the speech CLI.

#### Scenario: Evidence and uncertainty
- **WHEN** a grid with words, aligned text columns, linked boxes, a blank frame and ambiguous partial material are supplied
- **THEN** prioritize the grid and columns as tables and linked boxes as diagrams, skip blank content and keep ambiguous content for review. Test code, lists, photos and changed cells. Check previously collected meeting frames.

#### Scenario: Reuse and failure
- **WHEN** the same pixels are supplied again with different timestamps
- **THEN** reuse a verified byte digest with matching algorithm, models and engine settings without another OCR call. Use current timestamps. Reject paths outside the frame directory, report corrupt inputs or OCR failures without caching a successful decision. Keep source frames accessible when dependencies are absent.

### Requirement: Economical visual pass
The CLI SHALL support --edge --frames-only for explicit ranges without transcription, audio capture or a second browser for metadata. Compare sampled images before encoding. Reuse only verified complete results for the same video, interval, speed and algorithm version. Keep normal transcript behavior.

#### Scenario: Visual pass and repeat
- **WHEN** a range is requested twice
- **THEN** use one Edge session for that range and none on a valid cache hit. Refresh or damaged data requires another pass. Preserve original times, wait for brief buffering in place and reject jumps, access gates and failed pixel reads.

#### Scenario: Moving presenter
- **WHEN** a slide stays visible beside a moving webcam
- **THEN** suppress redundant encodings while retaining a sampled change of slide, detail or zoom. Measure saved count and bytes on the 122 cached samples, check the table, full diagram and close-up. Document sampling limits.

#### Scenario: Returning to an earlier slide
- **WHEN** an earlier view returns after a different slide within the bounded visual history
- **THEN** reuse the PNG and record the new time. Keep changed views after scrolling or zooming. Reuse verified notes for duplicate content, checking new areas separately.

### Requirement: Signed-out playback
The skill SHALL isolate Edge InPrivate playback, never use account credentials or other application audio, dismiss only optional login prompts and stop on mandatory login, CAPTCHA or inability to verify the source.

#### Scenario: Repeated dismissal
- **WHEN** an optional prompt appears twice
- **THEN** dismiss both without activating login and stop if a mandatory gate replaces them

#### Scenario: Consent and optional login
- **WHEN** a recognized YouTube cookie dialog on the requested watch page also includes a login link
- **THEN** select only a unique visible enabled Reject all or Отклонить все button and wait for dismissal, without accepting, logging in or inspecting cookies
- **AND** dismiss each subsequent optional login prompt once, including during playback, rechecking source and player

#### Scenario: Unsafe or stalled dialog
- **WHEN** a mandatory check, unknown dialog, ambiguous action or wrong page is visible
- **THEN** stop without clicking, and never retry a stuck button

### Requirement: Media clock and completion
The recorder SHALL use original video timestamps, reject incomplete captures and exclude pauses and advertising. Keep 1x by default and restore tempo for experimental 2x.

#### Scenario: Interval at offset
- **WHEN** playback pauses, buffers or jumps inside a nonzero interval
- **THEN** do not shift subsequent words and never cache a capture with missing speech as complete

### Requirement: Explicit illustrations
The recorder SHALL capture visual candidates only on request, preserving original timestamps and avoiding duplicate stable images. The skill SHALL select relevant diagrams and tables and integrate them with the transcript.

#### Scenario: Cached text and new illustrations
- **WHEN** illustrations are requested for an already transcribed range
- **THEN** obtain frames without repeating speech recognition, keep meaningful changes and mark unclear table cells

### Requirement: Automatic cleanup after verified completion
The next version SHALL automatically remove only temporary audio, unused frames, intermediate files and diagnostic logs created by the current job after final verification. Cleanup SHALL preserve final outputs, timestamped speech cache, source frames for retained materials, their classification data and all dependencies needed for reuse. Record dependencies in a job manifest and update cache indexes so discarded frames cannot produce a false complete cache hit.

#### Scenario: Completed illustrated transcript
- **WHEN** final Markdown, requested Markdown tables, Excalidraw files, links and speech cache pass verification and exactly one of three temporary frames supports a retained illustration
- **THEN** keep that frame, remove the other two and disposable audio and logs, and verify that the transcript and illustration remain reusable without repeating ASR or OCR

#### Scenario: Unfinished work or frame export
- **WHEN** processing stops before verification, a requested deliverable is missing, a link fails validation or the job awaits manual illustration work
- **THEN** skip cleanup and retain progress for resumption
- **AND** a frames-only export SHALL retain all exported frames and their manifests

#### Scenario: Safe deletion scope
- **WHEN** cleanup runs
- **THEN** require a valid job manifest or delete nothing. Immediately before each deletion verify file identity, ownership, disposable category and containment in the dedicated job directory. Skip replaced files, links, junctions and paths traversing them. Never remove user inputs, previous runs, shared files, other jobs or unlisted files.

#### Scenario: Partial failure and retry
- **WHEN** deletion is interrupted or access is denied
- **THEN** keep the verified result and a separate durable report of actual deleted file counts and bytes, skips and failures. Retry only remaining eligible files without double counting. A repeat after success removes zero files.

#### Scenario: Separate outputs and manual review
- **WHEN** more than one document uses the same speech interval
- **THEN** isolate disposable artifacts per output. Require --finalize with verified table and drawing counts for illustrated documents. Reject missing speech rows, mismatched counts, unresolved drawings or missing frame dependencies before cleanup.
