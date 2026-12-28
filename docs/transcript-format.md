# Transcript format

Every session is stored in its own directory under the data directory.
The default data directory is `~/Library/Application Support/live-interpreter` on macOS and `$XDG_DATA_HOME/live-interpreter` (or `~/.local/share/live-interpreter`) elsewhere.
Set `client.data_dir` in the configuration to use another place; see [configuration.md](configuration.md).

```text
sessions/
└── 20261219-140502-k3fq/
    ├── session.json        session details; rewritten on stop and on rename
    ├── journal.jsonl       append-only source of truth; one record per line
    ├── transcript.json     export, generated from the journal
    ├── transcript.md       export, generated from the journal
    └── metrics.json        latency and reliability numbers of the session; no text
```

The session identifier is the local start time followed by four random characters, so directories sort by time and never collide.
A session that ends without any segment is not kept.
Both exports are generated from `session.json` and `journal.jsonl` only, so `li export <id>` can regenerate them at any time.
`metrics.json` is written once when the session stops; a session recovered after a crash has none.

## session.json

| Field | Type | Meaning |
| --- | --- | --- |
| `schema_version` | int | `1` |
| `id` | string | Session identifier. |
| `title` | string | Given by the user, or built from the start time, for example `Session 2026-12-19 14:05`. |
| `started_at`, `ended_at` | ISO 8601 with offset | `ended_at` is `null` while the session is live. |
| `source_lang`, `target_lang` | string | `en`, `vi` |
| `sources` | list | Captured sources, for example `[{"source": "system"}, {"source": "mic"}]`. |
| `engines` | list | `{from_ms, endpoint, profile, asr, mt}` for each engine used, in order. |
| `recovered` | bool | `true` when the session was finalised after the application stopped unexpectedly. |

## journal.jsonl

Each line is one JSON object with a type field `t`.
Each record is flushed to disk when it is written.
After a crash, a torn last line is ignored.

| `t` | Fields | Written when |
| --- | --- | --- |
| `segment` | `id`, `source`, `start_ms`, `end_ms`, `text` | A final segment arrives. |
| `translation` | `id`, `text` or `error` | A translation arrives. |
| `gap` | `source`, `start_ms`, `end_ms`, `reason` | Audio was lost or dropped. |
| `engine` | `from_ms`, `endpoint`, `profile`, `asr`, `mt` | An engine starts to be used. |

Times are milliseconds on the session timeline, which starts at 0 when the session starts.
Segment identifiers increase over the whole session, across audio sources and across engines.
A later `segment` record with the same `id` replaces the earlier one.

## transcript.json

Version 1 of the machine-readable export.

- `schema_version`: `1`.
- `session`: the fields of `session.json` without `schema_version`.
- `segments`: every final segment, ordered by start time across sources.
  Each has `id`, `source` (`system`, `app`, `mic`, `mic-them` or `file`), `start_ms`, `end_ms`, `text` and `translation`.
  `mic-them` is the client, whom the live app heard only in the microphone because the sound of the Mac was lost.
  When there is no translation, `translation` is `null` and `translation_error` says why: the engine's error, or `missing` when the session ended before the translation arrived.
- `gaps`: time ranges in which audio was lost or not processed, ordered by start time, each with `source`, `start_ms`, `end_ms` and `reason`.

Programs should ignore fields they do not know, so later versions can add fields without changing `schema_version`.

```json
{
  "schema_version": 1,
  "session": {
    "id": "20261219-140502-k3fq",
    "title": "Session 2026-12-19 14:05",
    "started_at": "2026-12-19T14:05:02+07:00",
    "ended_at": "2026-12-19T15:03:10+07:00",
    "source_lang": "en",
    "target_lang": "vi",
    "sources": [{ "source": "system" }, { "source": "mic" }],
    "engines": [
      { "from_ms": 0, "endpoint": "local", "profile": "mac", "asr": "whisper", "mt": "llm" }
    ],
    "recovered": false
  },
  "segments": [
    {
      "id": 1,
      "source": "system",
      "start_ms": 4210,
      "end_ms": 7830,
      "text": "Good morning, can everyone hear me?",
      "translation": "Chào buổi sáng, mọi người có nghe rõ tôi không?"
    },
    {
      "id": 2,
      "source": "mic",
      "start_ms": 8400,
      "end_ms": 9650,
      "text": "Yes, loud and clear.",
      "translation": null,
      "translation_error": "timeout"
    }
  ],
  "gaps": [
    { "source": "system", "start_ms": 600000, "end_ms": 615000, "reason": "engine_unavailable" }
  ]
}
```

## transcript.md

The same segments and gaps in the same order, for reading without any tool.
The header gives the title, date, duration, languages, sources and engines.
Each segment shows the time since the start of the session, the audio source (`Mic (me)` for the user's own speech), the English original and the Vietnamese translation, or `(not translated)`.
Gaps appear at their position, for example `_[00:10:00] Gap of 15 s on system: engine unavailable._`.

## metrics.json

```json
{
  "latency_ms": {
    "first_partial": {"p50": 640, "p95": 910, "count": 42},
    "final": {"p50": 820, "p95": 1300, "count": 42},
    "translation": {"p50": 450, "p95": 900, "count": 41}
  },
  "translations": {"done": 41, "failed": 1},
  "failovers": 0,
  "reconnects": 0,
  "gaps": {"count": 1, "ms_by_reason": {"capture": 1200}},
  "dropped_audio_ms": 0,
  "engines": [{"endpoint": "local", "profile": "mac", "asr": "mlx-community/whisper-large-v3-turbo", "mt": "gemma4:e4b"}]
}
```

Latencies are percentiles over the segments of the session, in milliseconds:

- `first_partial`: from the start of a segment's speech to its first text.
- `final`: from the end of a segment's speech to its final text.
- `translation`: from a final to its translation.

A latency is `null` when the session had no such event.
The time a moment of speech happened is taken from when its audio reached the client, so with `li start --file --fast` the latencies are not meaningful.
`failovers` counts changes of the engine endpoint in use and `reconnects` the times the client lost its engine.
`dropped_audio_ms` is audio that never reached an engine because the client's 60-second replay buffer overflowed.
