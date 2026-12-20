# Установка на Windows

Клонируйте репозиторий целиком. Сохраните рядом каталоги `youtube-transcript` и `dion-secretary`. Агенту нужен доступ к обоим. Код распространяется по лицензии репозитория. Для моделей и зависимостей действуют их собственные лицензии.

1. Выполните [настройку Dion](../dion-secretary/references/setup.md), включая раздел Optional GigaAM-v4 для распознавания без субтитров. Для обработки готовых файлов расширение записи встреч не требуется. Используйте Python 3.12 из окружения Dion с PyAV и faster-whisper. Установите в него `python -m pip install yt-dlp`. Для GigaAM нужны отдельное окружение, веса и FFmpeg.
2. Укажите путь к JSON через `DION_SECRETARY_CONFIG`. Без переменной скрипт ищет `%LOCALAPPDATA%\DionSecretary\config.json`, затем `dion-secretary/config.json`. Укажите абсолютный путь `runtime` вне репозитория. Рядом с каталогом runtime скрипт хранит данные в `youtube-transcript/cache`. Оставляйте кеш, настройки и записи локально.
3. Для режима Edge нужны Microsoft Edge и Node.js (проверяйте доступность node через PATH или задайте YT_TRANSCRIPT_NODE). Из родительской папки runtime выполните `npm install --prefix ./youtube-transcript/browser --ignore-scripts --no-fund --no-audit --save-exact playwright-core@1.56.1`. Для иллюстраций задайте YT_OCR_PYTHON с путём к Python с opencv-python, numpy и tesserocr и YT_OCR_MODELS с путём к каталогу с rus.traineddata и eng.traineddata.

## Проверка

Из корня репозитория выполните `python -X utf8 -B tests/test_yt_transcript.py`. Тесты работают без сети.

Для ручной проверки укажите в PowerShell переменную `$video` с адресом доступной вам записи длиннее минуты и `$out` с новым путём к Markdown вне репозитория.

```powershell
python -X utf8 -B youtube-transcript/scripts/yt_transcript.py $video --inspect
python -X utf8 -B youtube-transcript/scripts/yt_transcript.py $video --range 00:10-00:50 --output $out
```

Сверьте границы, текст и источник в документе. При отсутствии подходящих субтитров скрипт распознаёт звук локально. При обязательном входе остановитесь. Для работы с полной локальной записью см. [примеры запуска](SKILL.md).
