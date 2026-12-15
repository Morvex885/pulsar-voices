# Проверка и выпуск

## Версии и входные файлы

`VERSION` задаёт SemVer приложения и образа. Патч — исправление обработчика, минорная
версия — новые возможности без изменения контракта, мажорная — несовместимые изменения.
Обработчики привязаны к Git-ревизии OCI, версии Python-зависимостей — к lock-файлам той
же ревизии. Отдельная версия весов в `voices/alisa/manifest.json`. Не требуется
переобучение или повторная загрузка модели для исправления сервера. Не заменяйте файлы
релиза, старые теги и модели; для отката укажите прежний тег или digest GHCR.

Для `alisa-v1` используйте оригинальную ONNX-пару эпохи 1309. Не конвертируйте граф.
При загрузке модели `tools/prepare.py` проверяет SHA-256 по Git **до** чтения архива,
проверяет точные имена, типы, размер и SHA каждого файла, пишет в новый временный
каталог. Не используйте `tar -x` для непроверенного архива. Код форка скачивается при
подготовке с GitHub по фиксированной ревизии и проверяется отдельно. Если GitHub
перепакует исходный архив, сравните дерево с проверенным коммитом, прежде чем менять SHA.

```sh
# Только хранитель исходной ONNX-пары. Нужен свежий каталог dist/.
python3 tools/prepare.py pack --voice "$MODEL_DIR"
python3 tools/prepare.py verify dist/pulsar-alisa-v1.tar.gz
cmp dist/SHA256SUMS voices/alisa/SHA256SUMS
python3 tools/prepare.py fetch --archive dist/pulsar-alisa-v1.tar.gz
```

При подготовке **новой** модели сначала зафиксируйте SHA исходных файлов, сведения
о происхождении и правах в новом манифесте, обновите версию/имена входов в упаковщике,
затем после независимой сверки положите `SHA256SUMS` в Git. Архив содержит модель,
конфигурацию, пять таблиц eSpeak, `manifest.json`, материалы словаря и лицензии.
Он не содержит Python, библиотек CPU, образа Docker и обучающих данных. Обработчики
поставляются с Git-ревизией приложения. При изменении NOTICE до первого выпуска
пересоберите архив и обязательно обновите обе контрольные суммы.

## Проверки до выпуска

```sh
uvx ruff@0.17.7 check training evaluation tools runtime tests
uvx ruff@0.17.7 format --check training evaluation tools runtime tests
PYTHONPATH=runtime python3 -m unittest discover -s tests
# После релиза модели вместо локального fetch выше: python3 tools/prepare.py fetch
bash tools/image.sh build
bash tools/image.sh test
```

Проверяйте на каждой архитектуре нативно. В сборке `pip check`, сверка весов и таблиц,
загрузка Silero без сети. При запуске контейнера `--network none`, клиент внутри
контейнера, квота 2 CPU и 2 ГБ RAM, `/data` не содержит модели. Тесты сверяют метки,
формат и ненулевые отсчёты PCM, `AudioStop`, запросы в одном соединении, переподключение,
звук до конца потока, обычный запрос после потока, отказ неизвестному голосу и SIGTERM.
`tests/bridge.py` проверяет владение ссылками Python внутри eSpeak.

Для сравнения с эталоном запустите оба контейнера по отдельности без сети, с каталогом
`tests` на `/tests:ro`. Используйте `docker exec` и сохраните вывод на хосте:

```sh
docker exec "$REF" python /tests/representations.py --voice-dir /data > build/reference.json
docker exec "$NEW" python /tests/representations.py --voice-dir /voice > build/new.json
diff -u build/reference.json build/new.json
docker exec "$REF" python /tests/smoke.py --reference --output - > build/reference-audio.json
docker cp build/reference-audio.json "$NEW:/tmp/reference-audio.json"
docker exec "$NEW" python /tests/smoke.py --compare /tmp/reference-audio.json --output - > build/new-audio.json
```

`tests/representations.sha256` — SHA-256 отчёта оригинала о тексте и фонемах для
`tests/phrases.txt`, а не сумма WAV. Шум синтеза меняет длительность и амплитуду.
Оценивайте отклонения и слушайте новые варианты [вслепую](evaluation.md), особенно
перед изменениями нормализации, модели, движка или словаря. Автотест не проверяет качество на слух.

## Порядок публикации владельцем

1. Не выпускать текущий `NOASSERTION`. Согласовать лицензию весов и проверить происхождение
   [базы](https://huggingface.co/rraaww/ru_piper/discussions/1), несмотря на Apache-2.0
   в карточке. Получить точные исходники таблиц от mitrokun: ревизию компилятора, списки
   слов и исключений, правила, фонетические файлы и команды. Сверить полученные файлы,
   не заменять рабочий `ru_dict` другим. Проверить права на словарные базы, условия
   зависимостей и полноту соответствующих исходников GPL/LGPL для обеих платформ.
   При необходимости приложить недостающие исходники отдельными файлами GitHub Release.
   Уточнить NOTICE, манифест, контрольные суммы, описание релиза и статус README.
2. Перед публичными действиями проверить **всю** публикуемую историю и данные автора,
   отсутствие приватных файлов/секретов, список файлов архива, содержимое Docker-контекста
   и согласовать с владельцем конкретные действия. Использовать отдельный репозиторий
   `Morvex885/pulsar-voices`, ветку `main`. Не импортировать прежнюю историю. Не применять
   force push. При первом создании `main` CI позволяет отсутствовать релизу модели,
   выполняя Python-проверки. Это не успешная проверка образа.
3. Создать черновик **только после согласования загрузки весов** и проверить состав.
   `gh` должен быть авторизован владельцем, локальный HEAD — уже проверенный удалённый
   коммит `main`. Пример для первой модели (не использовать для замены релиза):

   ```sh
   python3 tools/prepare.py verify dist/pulsar-alisa-v1.tar.gz
   cmp dist/SHA256SUMS voices/alisa/SHA256SUMS
   gh release create alisa-v1 --draft --target "$(git rev-parse HEAD)" \
     --title 'Alisa v1' --notes-file voices/alisa/release.md \
     dist/pulsar-alisa-v1.tar.gz dist/SHA256SUMS voices/alisa/NOTICE THIRD_PARTY_NOTICES
   ```

   После отдельного разрешения опубликовать черновик. Проверить `fetch` из чистого клона.
   URL: `https://github.com/Morvex885/pulsar-voices/releases/download/alisa-v1/pulsar-alisa-v1.tar.gz`.
4. До разрешения выпуска защитить `main` и окружение `ghcr-release` (обязательный
   проверяющий, только `main`), оставить единственного писателя пакета. Разрешить
   Actions репозитория запись пакета. Обычный CI не публикует образы. Проверить CI,
   вручную запустить `.github/workflows/release.yml` с `main` для согласованной версии.
   Нативные `ubuntu-24.04` и `ubuntu-24.04-arm` передают в публикацию только проверенные
   образы OCI и суммы. Эти артефакты тоже могут быть публичными. Публикация проверяет
   дайджесты конфигураций, обе платформы и отсутствие тега; не пересобирает образы.
   При сбое перезапускать весь workflow, не отдельную задачу старой попытки.
5. После публикации проверить видимость пакета GHCR, при необходимости сделать его
   публичным. Из чистой Docker-конфигурации проверить индекс и **анонимное** скачивание
   на обоих нативных хостах, сравнить digest с Actions, выполнить smoke ещё раз:

   ```sh
   export DOCKER_CONFIG=$(mktemp -d)
   image=ghcr.io/morvex885/pulsar-alisa:$(cat VERSION)
   docker buildx imagetools inspect "$image"
   docker pull "$image"
   docker tag "$image" "pulsar-alisa:$(cat VERSION)"
   bash tools/image.sh test
   ```

   В отчёт для Pulsar вносить фактические версии и digest, проверки по архитектурам,
   результат в Supervisor и отдельно ещё не проверенные сценарии.
