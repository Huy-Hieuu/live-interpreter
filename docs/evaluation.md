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

Evaluation caches are not session storage.
Never put private audio, transcripts or model files in the evaluation cache or commit them to the repository.
