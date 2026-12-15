# Pulsar Voices

[English](README.en.md) · [Обучение и экспорт](docs/training.md) · [Оценка](docs/evaluation.md)

Локальная озвучка русского текста для Home Assistant, [Pulsar](https://github.com/Morvex885/pulsar)
и других клиентов Wyoming. Голос **Alisa говорит только по-русски**. После загрузки образа
интернет, Python на хосте, аккаунты, ключи и видеокарта не нужны. Текст остаётся на вашем сервере.

[Релиз модели alisa-v1](https://github.com/Morvex885/pulsar-voices/releases/tag/alisa-v1) ·
[Архив с весами и словарями](https://github.com/Morvex885/pulsar-voices/releases/download/alisa-v1/pulsar-alisa-v1.tar.gz) ·
[Образ Pulsar Alisa в GHCR](https://github.com/Morvex885/pulsar-voices/pkgs/container/pulsar-alisa)

Для запуска готового образа `1.0.0` и для Pulsar Skills скачивать архив вручную
не нужно. Архив пригодится для самостоятельной сборки и проверки модели.

[На Linux amd64 и arm64](https://github.com/Morvex885/pulsar-voices/actions/runs/49544928636)
образ `1.0.0` скачали без авторизации и запустили без доступа контейнера к сети.
Проверены метки Supervisor, один голос `ru`,
обычный и потоковый синтез. Установку на Home Assistant OS отдельно не проверяли.

## Запуск и прослушивание

Для сервера и клиента на одном компьютере:

```sh
docker run -d --name pulsar-alisa --restart unless-stopped \
  -p 127.0.0.1:10200:10200 -e TTS_THREADS=2 ghcr.io/morvex885/pulsar-alisa:1.0.0
```

Или из корня проекта через Compose (не одновременно с предыдущей командой):

```sh
export PULSAR_VERSION=$(cat VERSION)
docker compose up -d
```

**У Wyoming нет авторизации. Не открывайте порт в интернет.** Если Home Assistant работает
на другой машине, вместо `127.0.0.1` укажите адрес TTS-сервера в доверенной локальной сети
(для Compose — `BIND_ADDRESS` перед `up`). Ограничьте доступ к порту на межсетевом экране.
Для двух контейнеров в общей сети можно не публиковать порт и подключаться по имени сервиса.

В Home Assistant откройте **Настройки → Устройства и службы → Добавить интеграцию →
Wyoming Protocol**. Укажите доступный из HA адрес сервера и порт `10200`. В настройках
русскоязычного голосового ассистента выберите Piper и `ru_RU-alisa-medium`. В разделе
«Медиа» откройте синтез речи, выберите этот движок и проигрыватель, введите «Все уже дома».
Если Piper несколько, проверьте адрес интеграции и список голосов. Английский TTS менять не нужно.

Получить пример WAV без колонки можно из клона проекта, используя Python внутри контейнера
(для Compose замените `pulsar-alisa` на `"$(docker compose ps -q alisa)"`):

```sh
docker exec -i pulsar-alisa python - --host 127.0.0.1 synth --voice ru_RU-alisa-medium \
  --text 'На улице минус 3 °C, ветер 7 м/с.' --out /tmp/voice.wav < evaluation/wyoming_tts.py
docker cp pulsar-alisa:/tmp/voice.wav ./voice.wav
```

## Голос и ресурсы

| Голос | Версия весов | Движок | Аудио |
|---|---|---|---|
| Alisa · `ru_RU-alisa-medium` | `alisa-v1`, эпоха 1309 | Piper medium, один диктор | 22 050 Гц, моно, PCM16 |

Поддерживаются единицы, числа, `ё`, контекстные ударения и названия вроде Spotify, YouTube,
Zigbee и OpenAI внутри русских предложений. Это не поддержка английской речи. Ударение можно
указать знаком `+` перед гласной: «зам+ок на двери», «старый з+амок». Сложные числа лучше
писать словами. Имена, омографы и интонация длинных вопросов иногда требуют ручной проверки.
Попробуйте «Будильник на 6:45», «Закрой двери», «Включи Spotify», «Курс доллара составляет
91 рубль 25 копеек». [Особенности обработки и контракт](docs/architecture.md).

Начните с двух CPU и 2 ГБ RAM — ориентир по исходной поставке, не гарантированный минимум.
`TTS_THREADS` — целое от 1 до 16, по умолчанию 2. Не ставьте больше выделенной квоты CPU.
Параметр `threads` из `/data/options.json` Supervisor приоритетнее переменной. В обычном
Docker файл не нужен. Не монтируйте том поверх `/voice`: там уже лежит модель.
`DEBUG=1` только для диагностики: в журнал попадёт текст. Первый ответ может быть медленнее
из-за загрузки модели; если каждый медленный, проверьте CPU и память через `docker stats`.
При ошибке запуска смотрите `docker logs pulsar-alisa` или `docker compose logs alisa`.
Если HA не подключается, проверьте адрес именно **из сети HA**, порт, firewall и занятость порта.
При `manifest unknown` сверьте имя образа и тег с опубликованной версией.

## Обновление, откат и удаление

Тег образа версионируется отдельно от весов. Запишите прежний тег. Для Compose задайте
`export PULSAR_VERSION=1.0.0` с нужной версией и выполните `docker compose pull && docker compose up -d`.
Для `docker run` сначала скачайте целевой тег (`docker pull ghcr.io/morvex885/pulsar-alisa:1.0.0`),
затем `docker rm -f pulsar-alisa` и повторите команду запуска с этим тегом. Для отката таким же
способом верните предыдущий тег. Удаление: переключите ассистента на другой голос, удалите
только соответствующую запись Wyoming в HA, выполните `docker compose down` или
`docker rm -f pulsar-alisa`. Если образ больше не нужен, `docker image rm ghcr.io/morvex885/pulsar-alisa:1.0.0`.

## Из исходников

Linux, Git, Python 3.12 и Docker с Buildx. Для уже скачанного архива вместо первой команды используйте
`python3 tools/prepare.py fetch --archive /path/to/pulsar-alisa-v1.tar.gz`.

```sh
python3 tools/prepare.py fetch
bash tools/image.sh build
bash tools/image.sh test
```

Локальный тег вместо GHCR: `pulsar-alisa:$(cat VERSION)`. [Сборка, выпуск и проверки](docs/release.md).
[Обучение на своих записях и экспорт](docs/training.md) не нужны для готового образа.

## Благодарности и права

Спасибо mitrokun за [русские словари и доработки Wyoming](https://github.com/mitrokun/espeak-ng-data/tree/ee2e19b3cd16cde72cab0e67b7c131adf74e05d5),
авторам Piper, eSpeak NG, Wyoming, Silero Stress и `rraaww/ru_piper`.
Код проекта и вклад Morvex885 в дообучение — [GNU AGPL-3.0-only](LICENSE).
[Сторонние компоненты](THIRD_PARTY_NOTICES) сохраняют свои лицензии. У базы `mari`
заявлена Apache-2.0, у таблиц eSpeak — GPL. Происхождение всех записей базы и полнота
исходников бинарного словаря не подтверждены: [подробности](voices/alisa/NOTICE).
Записи, обучающие наборы и чекпойнты не распространяются.

Проект независимый, не является официальным продуктом Яндекса, не связан с Яндексом и не
подразумевает его одобрения.
