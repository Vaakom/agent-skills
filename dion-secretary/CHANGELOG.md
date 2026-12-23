# Changelog

## 2.8.0 - 2026-12-23

- Подтверждённое закрытие привязанной вкладки запускает ожидание возврата на 60 секунд. Один итоговый алерт после сохранения аудио. В реестре встреч отображаются комната, наличие стенограммы и протокола. Команды meetings, meetings --pending и meetings --without-minutes не запускают распознавание.

## 2.7.0 - 2026-12-22

- Снимки демонстрации по запросу. При подготовке протокола добавляются ссылки на локальные PNG с временем съёмки.

## 2.6.1 - 2026-12-22

- Один запрос предупреждения на дорожку за запись. Повторные разрывы сохраняются в журнале без новых окон.

## 2.6.0 - 2026-12-20

- GigaAM и Whisper используют независимую библиотеку vaakom-speech 0.1.0. Сохранены настройки моделей, пользовательский обработчик, продолжение Whisper и протоколы. Установка описана в references/setup.md.

## 2.5.0 - 2026-12-01

- Upgrade the Dion speech engine to official GigaAM-v4 RNNT and use the `e2e` decoding head with word timestamps.
- Keep v4 assets separate from v3, preserve offline recognition, and pin the official source revision.
- Validation: GigaAM 1.0.0 installed without changing Torch 2.10.0+cpu; official v4 checkpoint checksum passed; synthetic offline worker check and skill-health static audit passed. Real-speech accuracy was not evaluated.

## 2.4.0 - 2026-11-29

- Retry interrupted remote loopback capture on the original matching endpoint and preserve segment timing and coverage gaps.
- Allow explicit partial processing of finalized sessions with readable WAV tracks and preserve the completeness notice.
- Validate Whisper checkpoint identity and select the newest valid snapshot while batching progress writes.
- Flag missing or unresolved decision and task references in Codex minutes.
- Save minutes-stage model token counts when available.

## 2.3.0 - 2026-11-19

- Diagnose installed manifest versus fresh observed extension/host versions without treating files as proof of activation.
- Save a human-readable recording summary and include it in stop status and automatic completion notifications.


## 2.2.0 - 2026-11-19

- Add per-track written-frame health, stale-buffer/duration-gap warnings and finalized WAV recording reports. Preserve elapsed-time compatibility and capture policy.
- Isolate doctor checks and avoid starting an optional Ollama service.
- Synthetic validation is recorded in the reliability report; no live audio capture.


## 2.1.5 - 2026-11-10

- Keep recording remote audio when the microphone is absent or fails to open; expose the limitation in status and a Windows notification.
- Request a persistent Windows alert when recording startup fails, while preserving the command error.
- Add synthetic checks for microphone fallback and startup alert routing; no live meeting was captured.

## 2.1.4 - 2026-10-30

- Prefer machine-local configuration outside the synchronized vault; retain explicit override and legacy fallback.


## 2.1.3 - 2026-10-27

- Validation: 67 portable synthetic skill tests and 11 synthetic recorder integration tests passed; static skill audit passed. No live capture, real speech recognition, meeting UI or notification delivery was tested.

- Reconcile current behavior with portable public instructions; preserve machine setup and operational history in ignored local files.
- Keep bundled GigaAM setup guidance and update the workflow to name the bundled worker.
- Restore configuration diagnostics and include transcript-link checks in the synthetic suite.

## 2.1.2 - 2026-10-25

- Require reviewing the workflow on every skill change and updating affected steps and tools.

## 2.1.1 - 2026-10-25

- Add a compact Mermaid workflow with tools and explicit processing/provider routing.

## 2.1.0 - 2026-10-23

- Stop on bound meeting-window closure or whole-browser closure; other meeting signals remain advisory.
- Preserve audio before the persistent completion dialog; retain stop/advisory evidence.
- Missing journals and monitor failures no longer block requested audio capture.
- Add stable transcript anchors and minutes timestamp links, preserving backups and source-hash checks.

## 1.12.2 - 2026-10-22

- Discover default speaker journals from explicit DION_JOURNALS_ROOT / DION_HELPER_RUNTIME or external application data rather than the obsolete in-vault runtime. Explicit journal_root remains authoritative.

## 1.12.1 - 2026-10-22

- Move the maintained GigaAM worker and model loader into this skill; default processing no longer needs a products directory or an absolute worker path.
- Include optional dependency requirements, explicit model setup and a configurable offline synthetic worker check. Keep environments, downloads and model weights external.
- Remove obsolete comparison experiments from the local products tree. Explicit custom-worker overrides remain supported; existing speech/model choices are unchanged.
- Validation: 58 synthetic tests passed; the bundled worker decoded generated silence and strictly loaded hash-checked GigaAM weights offline. No meeting was recorded or transcribed.

## 1.12.0 - 2026-10-21

- Use one working source tree for development and publication; keep machine configuration and local operational history outside Git.
- Replace contradictory machine paths in shared instructions with configuration and an optional ignored local note.
- Bundle the maintained local-minutes implementation; keep compatibility entrypoints for the existing local product.
- Configure the journal root and support DION_SECRETARY_CONFIG for isolated checks and external configuration.
- Add installation examples and portable synthetic checks. Live recording and configured GigaAM processing require separate environment verification.

Earlier local history is retained in the external preparation backup; it is not a public release history.
