# Установка YouTube Transcript

Установите только каталог `youtube-transcript`. Команды ниже выполняются из него в отдельном окружении Python 3.12+. Обычный запуск ничего не устанавливает.

## Оглавление и субтитры

Установите `python -m pip install yt-dlp`. Для проверки запустите `python scripts/yt_transcript.py VIDEO_ID_11 --inspect` с идентификатором доступной записи. Главы, пригодные русские субтитры и готовые интервалы из кеша работают без моделей. При необходимости укажите Node.js через YT_TRANSCRIPT_NODE.

Конфигурация необязательна. По умолчанию данные хранятся в `%LOCALAPPDATA%/YouTubeTranscript` или `~/.local/share/YouTubeTranscript`. Приоритет настроек по убыванию — путь YT_TRANSCRIPT_CONFIG, файл config.local.json рядом с SKILL.md, затем config.json в папке по умолчанию. Папка runtime выбирается по YT_TRANSCRIPT_RUNTIME, затем по полю runtime, иначе используется папка по умолчанию. Кеш расположен в runtime/cache. Для существующей установки укажите прежнюю папку, непосредственно содержащую cache, browser и yt-dlp. Оставляйте конфигурацию, медиа и кеш вне Git.

## Распознавание речи по желанию

Установите `python -m pip install -r requirements-speech.txt av==16.1.0`. Используйте [настройку Speech to Text](https://github.com/Vaakom/speech-to-text) для подготовки модели. Существующие веса можно подключить по абсолютному пути. Выберите один из двух вариантов локального config.json и замените пути своими.

### Whisper

```json
{"runtime":"D:/Tools/youtube-transcript","speech_engine":"whisper","speech_model_dir":"D:/Models/whisper"}
```

### GigaAM v4 (по умолчанию для звука)

```json
{
  "runtime":"D:/Tools/youtube-transcript",
  "speech_engine":"gigaam-v4",
  "gigaam":{
    "python":"D:/Envs/gigaam/Scripts/python.exe",
    "model_root":"D:/Models/GigaAM-v4",
    "ffmpeg":"D:/Tools/ffmpeg.exe"
  }
}
```

Если субтитры отсутствуют или не прошли проверку, потребуется распознавание. Для повторной обработки после смены модели укажите `--force-asr`. Без этого готовые интервалы могут возвращаться с указанием исходного движка.

## Резервный режим Edge и иллюстрации

Для режима Edge нужны Microsoft Edge и Node.js (проверяйте доступность node через PATH или задайте YT_TRANSCRIPT_NODE). Из самой папки runtime выполните `npm install --prefix ./browser --ignore-scripts --no-fund --no-audit --save-exact playwright-core@1.56.1`. Для иллюстраций задайте YT_OCR_PYTHON с путём к Python с opencv-python, numpy и tesserocr и YT_OCR_MODELS с путём к каталогу с rus.traineddata и eng.traineddata.

## Проверка

Если скачан весь репозиторий, выполните из его корня `python -X utf8 -B tests/test_yt_transcript.py`. Эти тесты работают без сети.

Для ручной проверки укажите в PowerShell переменную `$video` с адресом доступной вам записи длиннее минуты и `$out` с новым путём к Markdown вне репозитория.

```powershell
python -X utf8 -B scripts/yt_transcript.py $video --inspect
python -X utf8 -B scripts/yt_transcript.py $video --range 00:10-00:50 --output $out
```

Сверьте границы, текст и источник в документе. При отсутствии подходящих субтитров скрипт распознаёт звук локально. При обязательном входе остановитесь. Для работы с полной локальной записью см. [примеры запуска](SKILL.md).
