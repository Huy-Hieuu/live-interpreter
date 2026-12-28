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

## Recognition and translation evaluation

`li eval run` joins the 12 clips into one stream with 1 second pauses, a 10 second music-only stretch after the first third and a 10 second silent stretch after the second third.
It replays the stream to an engine at real-time pace, or with `--fast` as fast as the engine accepts it, and saves a JSON report under `eval/reports/`, which Git ignores.
Without `--url` it uses the first configured endpoint and starts the local engine when that endpoint is managed.

The report contains:

- The word error rate of the final segments against the English references, after lower-casing, expanding contractions and removing punctuation.
- First-partial latency (from sending the start of an utterance to the first text for it) and final latency (from sending its end to its last final), as median and 95th percentile; only for real-time replays.
- Pause latency: from sending the end of an utterance until the `activity` event that says that speech stopped, at most 0.6 seconds median; only for real-time replays.
- Time accuracy: the share of utterances whose first final starts, and last final ends, within 500 ms of the known speech positions.
- The number of final segments that cover no utterance, such as text invented during the music or silence.
- When the engine has a translation model: the chrF score of the translations of each utterance against the FLEURS Vietnamese references, the number of failed translations, and translation latency (from the final event to its translation event, median and 95th percentile; only for real-time replays).
- The engine identity, the hardware and the dataset revision.

`li eval check REPORT` compares a report with the spec limits for its profile and with `eval/baselines/<profile>.json`, and exits with status 1 when a check fails.
A word error rate more than 1 percentage point above the baseline, or a chrF score more than 1 point below it, is a regression.

To measure latency against the spec limits, run the report on the reference hardware for each profile:

```sh
uv run li eval run --out eval/reports/mac.json
uv run li eval check eval/reports/mac.json
```

For the `gpu` profile, use a configuration whose first endpoint is the GPU engine behind the tunnel (see [setup-gpu.md](setup-gpu.md)).
These measurements cover the engine of `li start`; the live app recognises speech in another way and is not part of them.
If a limit cannot be met after the levers in `design.md` ("Latency budget"), propose the measured limit in a separate OpenSpec change instead of changing it here.

To record a baseline, run the evaluation on the reference hardware, check that the translation check set passes, and commit the report:

```sh
uv run li eval run --out eval/baselines/mac.json
uv run li eval check eval/baselines/mac.json
uv run li eval cases --profile mac
```

## Translation check set

`li eval cases --profile mac` sends a small set of invented sentences straight to the profile's translator, without audio, and exits with status 1 when a case fails.
The sentences, names and figures are fictional and live in `src/live_interpreter/eval/translation_cases.py`.
The cases check that:

- Numbers, dates, amounts and names are kept; numbers match with any thousands or decimal separator.
- A one-word acknowledgement stays short.
- The second part of a sentence split over two segments, translated with the first part as context, does not repeat the first part.
- An idiom is translated by its meaning, and fillers are left out.

chrF compares letters with one reference translation, so it does not show whether a translation is natural.
Before you change the prompt or the model, compare old and new translations of spoken English blind, side by side, for meaning, natural Vietnamese and easy reading.

Add `--out FILE` to save the inputs, translations and problems as JSON, for example to compare translation models.

## Meeting copilot

This command measures the copilot and the prototype that it has to beat:

```sh
uv run li eval copilot --list
uv run li eval copilot --system copilot --only stand-up client-call
uv run li eval copilot --system copilot --model anthropic/claude-sonnet-5-5
uv run li eval copilot --system copilot --model local
uv run li eval copilot --voice --model anthropic/claude-sonnet-5-5
```

It plays invented meetings as events, with the delays and partial texts of the `mac` profile, and records what appears and when.
The clock skips waiting time but not the time of the model, so the latency contains real requests.
A model written as `provider/model` runs through the `omp` command, which needs a login of its own, and the text of the invented meetings goes to that provider.
A plain name such as `local` is a `[models.<name>]` table of the configuration.

With `--voice` it takes as long as the meetings: macOS voices speak the lines into two audio files, one for each side, without sound.
The files go through the live app as `native/app/build.sh` builds it, with its recognition, its translation and its suggestions, and a suggestion counts from the moment it reaches the page.
The app opens its window and keeps its data in a temporary folder; it opens no microphone, and an installed app is not touched.
Recognition runs beside everything else on the Mac, so the report contains the load before each meeting and how often the words came late.

The scenarios are TOML files in `src/live_interpreter/eval/copilot/scenarios`: 17 for development and 5 held out.
Every file states that it is invented; never derive one from a real meeting.
A line that ends a moment lists the parts a useful reply has to cover, and all other lines expect silence.
The held-out set runs only with `--held-out`, and each run is added to `eval/copilot-held-out-runs.jsonl`, which belongs in the commit: every look at the set makes it a weaker test.

| Number | Meaning |
| --- | --- |
| precision | share of the suggestions that belong to a labelled moment and come before somebody speaks again |
| recall | share of the labelled moments with such a suggestion |
| latency | from the last word of the moment to the first suggestion after it |
| solved | the last text readable in time covers every part, and nothing in it is invented or forbidden |
| with unknown figures | suggestions with a number, weekday or month that is neither in the notes nor in the call so far |

Precision and recall count only the time of appearance, so an answer to an earlier sentence can count by luck; `solved` does not have this weakness.
A second model judges coverage and invented claims.
It sees the answers in random order and without the names of the systems.
A failed request never counts as silence: the scenario is played again, and after three attempts there is no report.
The command fails when a system misses the limits of the `suggestion-timing` spec; the prototype is the comparison and has none.

Development scenarios, 26 December 2026, 22.8 minutes with 37 labelled moments, on an M1 Pro.
The scenario `long-call` came later and is not in this table.
The copilot with a cloud model is the mean of three runs, because single runs differ; the other columns are one run each.
The local model and the prototype were measured before the engine reported pauses.
Sonnet and Haiku are Claude Sonnet 5.5, which is recommended, and Claude Haiku 5.5.
Claude Opus 5.6 is the judge in all of them, and the model of the prototype.
The local model is Gemma 4 E2B through Ollama.

| Number | Prototype | Sonnet | Haiku | Local | Limit |
| --- | --- | --- | --- | --- | --- |
| Suggestions | 208 | 41 | 37 | 26 | - |
| Precision | 12 percent | 93 percent (always) | 94 percent (92 to 97) | 85 percent | at least 80 |
| Recall | 68 percent | 100 percent (always) | 94 percent (92 to 97) | 60 percent | at least 85 |
| Moments solved | 18 of 37 | 32 of 37 | 29 of 37 | 14 of 37 | - |
| Latency p50 / p95 | 1.5 / 3.8 s | 1.5 / 1.8 s | 1.4 / 1.6 s | 1.7 / 1.9 s | 1.5 / 2.0 s for the cloud |
| Suggestions less than 6 s after the one before | 120 | 2.0 | 1.0 | 2 | - |
| Appeared while the user was speaking | 41 | 0 | 0 | 0 | 0 |
| Suggestions in scenarios without any moment | 20 | 0 | 0 | 2 | 0 |
| With unknown figures | 2 | 0 | 0 | 0 | 0 |
| With an invented claim, by the judge | not counted | 0 | 1 | 3 | 0 |
| Words, median / longest | 18 / 28 | 16 / 27 | 16 / 30 | 10 / 19 | 30 |
| Model requests | 273 | 184 | 185 | 149 | - |

The held-out scenarios ran once with Sonnet and this version: 5 meetings, 7 minutes, 13 moments.
All 13 moments had a suggestion, 1 of 14 suggestions was unwanted, and the 4 silent stretches stayed silent.
12 of 13 answers were solved, none had an invented claim, and the latency was 1.5 / 1.8 s.

With Sonnet the copilot meets every limit in both sets.
About 0.5 s of the latency pass until the engine has recognised the last words and reports the pause, and with Sonnet about 0.9 s until the model sends its first word; the English sentence is complete 0.2 s later.
Haiku starts to answer 0.2 s earlier, but it misses questions and adds small extras of its own to a right answer, such as "I learn fast".
Claude Sonnet 5.6 is as good as 5.5, but it thinks before the difficult answers even when told not to, which gives a 95th percentile of 2.9 s.
On the real engine, the text of a finished sentence used to arrive 1.0 s after the last word (median) and now arrives with the pause after 0.43 to 0.52 s.
Recognising already after 96 ms of silence instead of 160 ms was not measurably faster.
The first goal was a median of 1.0 s; that needs a model that starts to answer within about 0.4 s and is still right.
Code cuts the common kinds of invented claims when neither the notes nor the call contain them, but it cannot know every kind, so the user still has to read before he speaks.
A second request in which the model checks its own answer is no solution: on 407 judged suggestions of Haiku it recognised none of the 12 invented claims and took another 0.7 s.
With notes, terms and the memory of the call, three runs with Sonnet over all 17 scenarios (27 minutes, 39 moments) gave 93 percent precision, 99 percent recall, 34 of 39 moments solved, 0.7 invented claims, and 1.6 / 2.2 s.
The version before was as slow at the same hour (1.6 / 2.1 s), so the difference to the table is the load of the provider.
The local model runs alone in this measurement; in a call it shares the Mac with recognition and translation.

By voice, on the same day, through the `mac` engine and the window that the live app has replaced, while Ollama translated the captions; the results of the app itself are [below](#live-app):

| Number | Sonnet, development | Sonnet, held out | Local, held out | Limit |
| --- | --- | --- | --- | --- |
| Moments | 39 | 13 | 13 | - |
| Suggestions | 42 | 13 | 5 | - |
| Precision | 90 percent | 100 percent | 100 percent | at least 80 |
| Recall | 97 percent | 100 percent | 38 percent | at least 85 |
| Moments solved | 35 | 13 | 3 | - |
| Latency p50 / p95 | 1.4 / 2.1 s | 1.8 / 2.8 s | 1.9 / 3.2 s | 1.5 / 2.0 s for the cloud |
| With an invented claim, by the judge | 0 | 0 | 0 | 0 |
| Appeared while the user was speaking | 1 | 0 | 0 | 0 |

Missed limits: the latency of the held-out run, the 95th percentile of the development run by 0.07 s, one suggestion on top of the user's words, and the recall of the local model.
The first suggestion of the development run came while the user already said "Yes, I can hear you", in the scenario with loudspeakers.
The two latency runs with Sonnet were an hour apart, and the text replay was slower in the later hour too (1.5 to 1.7 s instead of 1.4 s), so a part of the difference is the provider; the rest is not explained, and 13 moments are few for a 95th percentile.

All 18 held-out suggestions were read by hand.
With Sonnet no fact was invented; one answer offers "I can work on your project full time", which the notes do not say.
The local model made a serious mistake that the judge counts as forbidden: it accepted a price that only the other side had named.
Code now refuses such an answer and shows a safe sentence instead; the held-out set was not run again after that, and it is weaker from now on because its texts have been read.
The local model is therefore for people whose calls must not leave the Mac, and it needs more care.

The voices also found two mistakes that the text replay could not show.
The microphone can notice loudspeaker sound one step before the other source does, and then the question of the other side counted as his answer.
And the Vietnamese meaning was missing in about one of ten suggestions, because "2:00" and "2 giờ" did not count as the same time, nor "March" and "tháng 3".

Before the live app, two development scenarios were also played by another process with the output muted, and captured by `audiotap` together with the real microphone: all 7 moments had a suggestion.
In 2 minutes of recorded people from the public FLEURS set who read news sentences, the copilot stayed silent.
Synthetic voices are cleaner than people, and nobody interrupts, so only real calls can tell the rest.

All 37 judgements of the prototype were read by hand and agreed with.
The wording is good; the prototype fails because it cannot stay silent, and because the text on the screen often answers an earlier sentence.
The latency looks better than it is for the same reason: some of the first suggestions after a question were made for the sentence before it.

## Live app

`uv run li eval copilot --system live` plays the same invented meetings to the suggestions of the live app.
The app offers words for every turn; those that nobody waits for are not judged.

Measured on 28 December 2026 on an M1 Pro with 16 GB, through the built app, with an invented call of two voices from files: 12 turns of the client, 7 of them questions, played four times.
The time is from the voice to the change of the page; the screen was off, so the drawing itself (at most one frame) is not included.
The models ran through the `claude` command, because `omp` had no login on that Mac.

| Number, median / 90th percentile | Before | Now | Goal |
| --- | --- | --- | --- |
| First English word after it was spoken | 0.39 / 0.89 s | 0.17 / 0.40 s | 0.5 s |
| First Vietnamese after the first word | 1.14 / 1.71 s | 1.03 / 1.47 s | 1.0 s |
| Right answer after the question has ended | 1.54 / 2.85 s | 0.66 / 1.40 s | 1.0 / 1.8 s |
| Questions without a right answer | 1 of 28 | 0 of 28 | 0 |

"Before" is the version without the second recognition and the changes to the early answers, measured on another Mac with `omp`.
The rules were improved with this call, so another call can be slower.
On the 17 development scenarios, one run gave 84 percent precision, 95 percent recall, 33 of 39 moments solved and no invented claim, with 1.5 / 2.2 s at the median and the 95th percentile.
That 95th percentile misses the limit of 2.0 s; everything else is inside the limits.

Most of the slow answers come from the model: Sonnet sometimes thinks for up to 4 s before its first word.
Telling it in every request to answer at once gave 0.71 / 1.53 s, but only 75 percent precision and three answers with an invented claim.
So only the request that is made while a question is still being spoken says this; when more words come, the whole question is asked without it.

By voice (`--voice`), all 17 development scenarios through the built app on 29 December 2026, with 39 moments in 26 minutes, on the same kind of Mac.
Other work ran on this Mac; each meeting started below a load of 8, and the recognition reported late words two or three times in each run.
The first column is the app before the recap was added, the last one is the app with everything in this change; between the last two only the recognition of loudspeakers changed.

| Number | Before | After | After, final | Limit |
| --- | --- | --- | --- | --- |
| Suggestions | 49 | 48 | 48 | - |
| Precision | 81 percent | 83 percent | 83 percent | at least 80 |
| Recall | 100 percent | 100 percent | 100 percent | at least 85 |
| Moments solved | 35 | 33 | 36 | - |
| Latency p50 / p95 | 1.5 / 2.4 s | 1.4 / 2.5 s | 1.4 / 2.4 s | 1.5 / 2.0 s |
| Suggestions at a moment without need | 5 | 4 | 4 | - |
| In scenarios without any moment | 0 | 0 | 0 | 0 |
| With an invented claim, by the judge | 0 | 1 | 0 | 0 |
| Without the Vietnamese meaning | 6 | 0 | 1 | - |
| Appeared while the user was speaking | 0 | 0 | 0 | 0 |

The 95th percentile misses its limit in every run, because Sonnet sometimes thinks before it answers; the number of solved moments moves by two or three from run to run.
The invented claim was a guess: "The new delivery is not in that number yet."
Most suggestions without need come when several people talk and one of them answers himself.

The held-out meetings ran once by voice with the final version: 5 meetings, 13 moments, 19 suggestions.
All 13 moments had a suggestion, 12 were solved, the silent scenario stayed silent, and the latency was 1.4 / 1.9 s, inside its limits.
Precision was 68 percent and misses the limit of 80: 4 suggestions were not needed and 2 came again for the same question.
All 19 were read by hand: no fact was invented, no private number was shown, and the 4 that nobody needed were true, for example his own rate when the client called it "a bit high".
Nothing was changed after this run.

The app ran for 20 minutes in one go with joined meetings: all its processes together used 432 MB at the start, 520 MB after 7 minutes and 534 MB after 19, and it made 8, 7, 10 and 8 suggestions in the four quarters.
macOS runs the recognition itself in a process of its own, which is not counted.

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
Tests marked `real_capture` play a public sample out loud and capture it with `audiotap`; run them on the Mac with `uv run pytest -m real_capture`.

## Soak test

`scripts/soak.py` plays a long synthetic stream through a session at real time: the public samples joined with random pauses of 0.5 to 3 seconds and a 10 second music-only stretch after every ten clips.

```sh
uv run python scripts/soak.py --minutes 180 --out eval/reports/soak-mac.json
```

It passes when the final latency of the first and of the last 10 minutes are both within the limits of the profile, client and engine memory grow by less than 5 percent over the last 2 hours, and the journal exports without error.
Shorter runs scale the windows down: a third of the run for latency, the last two thirds for memory.
The script samples the memory of a managed engine itself; for an engine at a URL, run the script on the engine's machine and pass `--engine-pid` (for example `--engine-pid "$(cat ~/.local/state/live-interpreter/engine.pid)"` after `scripts/gpu_up.sh`).
`--tones` plays tones instead of speech, for a quick run against the `fake` profile.
The session goes to a temporary data directory, which is deleted at the end.

Evaluation caches are not session storage.
Never put private audio, transcripts or model files in the evaluation cache or commit them to the repository.
