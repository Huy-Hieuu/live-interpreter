# Public evaluation data

Run `uv run li eval fetch` to download the evaluation samples.
The default cache is `eval/cache/fleurs/`, which Git ignores.
Use `--cache /path/to/cache` to store them elsewhere.
The command verifies the SHA-256 checksums before using downloaded or cached files.
It reports the file name if verification fails; remove the named file and rerun the command to fetch a clean copy.

The set is a pinned subset of 12 clips from the English (United States) test split of [Google FLEURS](https://huggingface.co/datasets/google/fleurs), licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
The English transcripts and Vietnamese references are matched by sentence ID in the English and Vietnamese test splits.
The first fetch downloads the English test archive, extracts only the selected clips and discards the archive.
The dataset revision, clip IDs and SHA-256 checksums are recorded in `src/live_interpreter/eval/datasets.py`.

## Contract suite against a real engine

The contract suite runs against the `fake` profile in CI.
To run it against a real engine on Apple Silicon, download the models once and start the engine:

```sh
uv sync --extra client --extra engine-mlx --extra eval
uv run li setup --profile mac
uv run li eval fetch
HF_HUB_OFFLINE=1 uv run li engine --profile mac --port 18765
```

In a second terminal, point the suite at the engine and at the public samples:

```sh
LI_ENGINE_URL=ws://127.0.0.1:18765 LI_CONTRACT_SAMPLES=eval/cache/fleurs uv run pytest tests/contract
```

With `LI_CONTRACT_SAMPLES` set, the suite speaks distinct public sentences instead of tones and waits for the engine to process its backlog before each stop.
Tests marked `real_model` are deselected by default; run them with `uv run pytest -m real_model`.

Evaluation caches are not session storage.
Never put private audio, transcripts or model files in the evaluation cache or commit them to the repository.
