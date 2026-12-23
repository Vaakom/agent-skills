# Dion Secretary — схема работы

```mermaid
flowchart TB
    A(["Команда пользователя · чат Codex"]) --> B{"Действие · Codex"}
    B -->|Запись| C["Проверка состояния и устройств<br/>secretary.py · status / devices"]
    C --> D{"Запись уже идёт?<br/>secretary.py"}
    D -->|Да| E["Сообщить состояние<br/>Codex + secretary.py status"]
    D -->|Нет| F["Записать микрофон + системный звук<br/>secretary.py start · PyAudioWPatch / WASAPI"]
    F --> G["Проверить обе дорожки и журнал Dion<br/>secretary.py status"]
    G --> H["Остановить и сохранить WAV<br/>secretary.py stop / meeting_autostop.py"]
    B -->|Остановка| H
    H --> I{"Запрошена обработка?<br/>Codex"}
    I -->|Нет| Z(["Аудио сохранено"])
    I -->|Да| J["Распознать речь выбранным движком<br/>secretary.py process · настроенный ASR<br/>vaakom_speech.transcribe_tracks"]
    B -->|Готовая запись| J
    J --> K["Привязать имена из журнала Dion<br/>dion-speaker-helper · auto_journals.py / speaker_names.py"]
    K --> L["Экспортировать стенограмму и временные метки<br/>secretary.py process"]
    L --> M{"Подготовка протокола<br/>Codex"}
    M -->|По умолчанию| N["Прочитать полную стенограмму → черновик<br/>Codex"]
    N --> O["Проверить источник и сохранить протокол<br/>secretary.py finalize-minutes · minutes_handoff.py"]
    M -->|Явный запрос локальной модели| P["Выделить и проверить факты → локальный черновик<br/>local_minutes.py / fact_context.py<br/>Ollama · qwen3.5:9b по умолчанию"]
    O --> Q(["Ссылки на результаты · чат Codex"])
    P --> Q

    classDef action fill:#eef4ff,stroke:#7597ce,color:#172e50,rx:10,ry:10;
    classDef choice fill:#fff5db,stroke:#d6ad49,color:#584317;
    classDef terminal fill:#e8f5ed,stroke:#68a47d,color:#204d30;
    class C,E,F,G,H,J,K,L,N,O,P action;
    class B,D,I,M choice;
    class A,Z,Q terminal;
```

- Закрытие привязанной вкладки запускает ожидание возврата на 60 секунд. Возврат в комнату отменяет остановку. Закрытие привязанного окна или всего Chrome обрабатывается отдельно. При автоматическом завершении после сохранения аудио появляется одно итоговое уведомление.
- Список записей и материалов обновляется в заметке «Реестр записей Dion». Для очереди распознавания использовать `meetings --pending`, для стенограмм без протокола — `meetings --without-minutes`.
- После старта проверяются работа аудиопроцесса, поступление данных в обе дорожки и свежесть журнала Dion. Недоступный журнал не блокирует запись; имена остаются неподтверждёнными.
- Запись сохраняется независимо от обработки. Напоминания: через 60 минут, затем каждые 30 минут — `recording_reminders.py`.
- При ошибке Codex сообщает этап и известную причину; частичные записи и готовая стенограмма сохраняются. Движок распознавания и способ подготовки протокола автоматически не подменяются.
- Whisper и разделение по голосам включаются только по явному запросу. Основная схема показывает режим имён из журнала браузера.

Источник: [SKILL.md](SKILL.md). Схема сверена с инструкцией 2026-10-27.
- Выходные каталоги задаются параметрами sessions и notes. Настройки компьютера находятся в исключённых из Git config.json и references/local.md.
- GigaAM-v4 использует обработчик пакета vaakom-speech, Whisper — faster-whisper. Движок задаётся настройками; автоматического переключения нет.

Configuration: `secretary.py` loads the explicit `DION_SECRETARY_CONFIG` override or `%LOCALAPPDATA%/DionSecretary/config.json`, with legacy adjacent-file fallback. The recording workflow is unchanged.

Recording startup: `secretary.py start` checks the WASAPI loopback first. A missing or failed microphone leaves the remote WAV recording active, marks `microphone=unavailable` in status, and requests a Windows notification. If startup fails entirely, `start_with_alert` requests a persistent Windows dialog; the CLI still returns an error. These branches are covered by synthetic tests, without live audio capture.

Recording health: secretary.py callbacks count written frames; recording_health.py detects missing buffers and duration gaps. Status exposes each track separately. After WAV finalization, recording-report.json inspects actual durations; journal binding and unknown name coverage are separate. doctor isolates readiness checks without starting services.

Version diagnostics: installation_versions.py consumes fresh journal metadata. Stop: recording_health.py saves recording-summary.md; secretary.py returns it and appends it to automatic completion. Processing remains separate.

Recovery: secretary.py retries the original loopback endpoint and capture_recovery.py preserves source segments and timeline gaps. A finalized failed session can be processed explicitly with `--allow-partial`. The speech library validates resumable Whisper progress. minutes_handoff.py flags unresolved evidence references in Codex decisions and tasks and copies the completeness notice.

Token usage: token_usage.py saves `token-usage.json` in the minutes job folder, using Ollama response counters or a supplied Codex CLI completion event.
