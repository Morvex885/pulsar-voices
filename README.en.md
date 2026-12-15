# Pulsar Voices

[По-русски](README.md) · [Training and export](docs/training.md) · [Evaluation](docs/evaluation.md)

Run Russian speech synthesis locally for Home Assistant, [Pulsar](https://github.com/Morvex885/pulsar)
or any Wyoming TTS client. **Alisa speaks Russian only.** Once downloaded, the container needs
no network access beyond your client, host Python installation, GPU, account or API keys.
Text stays on your server.

[Alisa v1 release](https://github.com/Morvex885/pulsar-voices/releases/tag/alisa-v1) ·
[Model and dictionaries](https://github.com/Morvex885/pulsar-voices/releases/download/alisa-v1/pulsar-alisa-v1.tar.gz) ·
[Pulsar Alisa image on GHCR](https://github.com/Morvex885/pulsar-voices/pkgs/container/pulsar-alisa)

You do not need to download the archive separately to run image `1.0.0` or use Pulsar Skills.
The archive is for building from source and verifying the model.

[Native Linux amd64 and arm64 runners](https://github.com/Morvex885/pulsar-voices/actions/runs/49544928636)
pulled image `1.0.0` anonymously and ran it with networking disabled.
Tests covered Supervisor labels, a single `ru` voice,
standard and streaming synthesis. Installation on Home Assistant OS has not been tested.

## Start and listen

For a client on the same host:

```sh
docker run -d --name pulsar-alisa --restart unless-stopped \
  -p 127.0.0.1:10200:10200 -e TTS_THREADS=2 ghcr.io/morvex885/pulsar-alisa:1.0.0
```

Or, from the repository root, use Compose instead:

```sh
export PULSAR_VERSION=$(cat VERSION)
docker compose up -d
```

**Wyoming has no authentication. Never expose it to the Internet.** For a separate Home Assistant
host, replace `127.0.0.1` with the server's trusted LAN address (set `BIND_ADDRESS` before
starting Compose) and restrict access with a firewall. Containers on a shared private network
can use the service name without publishing port 10200.

In Home Assistant, go to **Settings → Devices & services → Add integration → Wyoming Protocol**.
Use an address reachable from HA and port `10200`. In your Russian voice assistant settings,
select Piper and `ru_RU-alisa-medium`. In Media, open Text-to-speech, select the engine and a
player, then try “Все уже дома.” Do not replace your English TTS. Alternatively, in the project
checkout, use the Python interpreter already in the container to make a local sample:

```sh
docker exec -i pulsar-alisa python - --host 127.0.0.1 synth --voice ru_RU-alisa-medium \
  --text 'На улице минус 3 °C, ветер 7 м/с.' --out /tmp/voice.wav < evaluation/wyoming_tts.py
docker cp pulsar-alisa:/tmp/voice.wav ./voice.wav
```

With Compose use `"$(docker compose ps -q alisa)"` instead of `pulsar-alisa` in those commands.

## Model and settings

Alisa (`ru_RU-alisa-medium`), `alisa-v1`, epoch 1309: single-speaker Piper medium, 22,050 Hz
mono 16-bit PCM. The Russian frontend handles units, numbers, ё, stress and names such as
Spotify and OpenAI within Russian text. This is not English TTS. Mark stress with `+` before
the vowel: “зам+ок на двери”, “старый з+амок”. Spell out tricky decimals. Names, ambiguous
stress and the intonation of long questions may need listening checks. Try “Будильник на 6:45”,
“Закрой двери”, “Включи Spotify” or “Курс доллара составляет 91 рубль 25 копеек.”

Start with two CPUs and 2 GB RAM, a reference configuration rather than a guaranteed minimum.
`TTS_THREADS` accepts integers 1–16 and defaults to 2. Match your CPU quota. Supervisor's
`threads` in `/data/options.json` takes precedence; this file is optional for standalone Docker.
Do not mount over `/voice`. Leave `DEBUG` unset: `DEBUG=1` logs input text. The first request
can be slower while loading the model. Check `docker stats` for persistent latency,
`docker logs pulsar-alisa` or `docker compose logs alisa` for startup errors. If HA cannot
connect, check the address from HA's network, firewall and port conflicts. `manifest unknown`
means the requested tag is unavailable. Check the image name and tag against the published version.

## Updates, rollback and removal

Image and weight versions are independent. Record the previous tag. For Compose export
`PULSAR_VERSION` with the desired tag and run `docker compose pull && docker compose up -d`.
For plain Docker, pull the target first (`docker pull ghcr.io/morvex885/pulsar-alisa:1.0.0`),
run `docker rm -f pulsar-alisa`, then repeat the launch command with that tag. Roll back by
repeating with the old tag. To remove, select another voice in HA and delete only the matching
Wyoming entry. Run `docker compose down` or `docker rm -f pulsar-alisa`, then optionally
`docker image rm ghcr.io/morvex885/pulsar-alisa:1.0.0`.

## Build from source

Use Linux, Git, Python 3.12 and Docker Buildx. For an existing archive replace the first command with
`python3 tools/prepare.py fetch --archive /path/to/pulsar-alisa-v1.tar.gz`.

```sh
python3 tools/prepare.py fetch
bash tools/image.sh build
bash tools/image.sh test
```

Use the local tag `pulsar-alisa:$(cat VERSION)` instead of GHCR. See the Russian guides for
[the runtime contract](docs/architecture.md), [testing and releases](docs/release.md),
[training and ONNX export](docs/training.md). Training is optional and separate from inference.

## Credits and licensing

Thanks to [mitrokun](https://github.com/mitrokun/espeak-ng-data/tree/ee2e19b3cd16cde72cab0e67b7c131adf74e05d5)
for the Russian dictionaries and Wyoming changes, and to the authors of Piper, eSpeak NG,
Wyoming, Silero Stress and `rraaww/ru_piper`. Original code and Morvex885's fine-tuning
contribution: [GNU AGPL-3.0-only](LICENSE). [Third-party components](THIRD_PARTY_NOTICES)
retain their licenses. The `mari` base declares Apache-2.0; eSpeak tables are GPL.
The full provenance of the base recordings and completeness of the dictionary sources
are unconfirmed; see the [model notice](voices/alisa/NOTICE). Training recordings, datasets
and checkpoints are not distributed. This independent project is not an official Yandex product,
is not affiliated with Yandex and is not endorsed by Yandex.
