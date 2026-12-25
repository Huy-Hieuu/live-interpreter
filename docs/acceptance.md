# Manual acceptance checklist

This checklist covers what automated tests cannot: real capture, real meeting applications, the caption window on a real screen, and a real failover.
Run it on the Mac with the models installed (see [user-guide.md](user-guide.md)) and, for the failover items, with the GPU server set up (see [setup-gpu.md](setup-gpu.md)).

Use public material only: a public video, and test calls with yourself or with someone who agreed to it.
Never copy text from a private session into the results.
Copy the filled-in checklist into the pull request description, and open an issue for every failed item.

## Before you start

- [ ] `uv run li doctor` passes every check.
- [ ] `uv run pytest` passes.
- [ ] Headphones are connected for the items that use the microphone.

## Capture

- [ ] System source: play a public English video in a browser and run `uv run li start`.
  Vietnamese captions appear in the window while the video plays.
- [ ] Application source: run `uv run li apps`, then `uv run li start --source app:<the browser's name>` with the same video.
  Captions appear; a sound from another application (for example a notification) does not appear in the captions.
- [ ] Connect or disconnect headphones while the video plays: captions continue within a few seconds, and the transcript shows a short gap at that moment.
- [ ] With show original on (window context menu), the English text is punctuated and capitalised like normal sentences.
- [ ] A name or term that recurs in the video is translated the same way each time.
- [ ] Stop with Ctrl-C, then `uv run li open`: the transcript has the English text, the Vietnamese text and no gaps except where the video was paused, and every segment's source is `system`.

## Meeting applications

For each application, start a test call, turn on the microphone in `li`, and speak a few sentences while the other side speaks too.

| Item | Zoom | Google Meet | Microsoft Teams |
| --- | --- | --- | --- |
| The other side's speech is captioned | [ ] | [ ] | [ ] |
| Your own speech is captioned, as source `mic` in the transcript | [ ] | [ ] | [ ] |
| With headphones, the other side's speech does not appear twice | [ ] | [ ] | [ ] |
| The meeting audio sounds normal to both sides | [ ] | [ ] | [ ] |

Use `uv run li start --mic`, or switch on the microphone in the menu bar app (`uv run li app`).

## Caption window

- [ ] The window stays above a browser in full-screen mode and above a meeting application in full-screen mode.
- [ ] The window can be moved and resized; it opens at the same place and size next time.
- [ ] The font size and opacity settings from its context menu apply at once and are kept.
- [ ] The status line reads `live on <endpoint>` while captions run.
- [ ] Take one screenshot above a full-screen application, showing a public video only, and attach it to the pull request.

## Meeting copilot

Use invented notes and a public video with questions, or a test call with someone who agreed to it.

- [ ] With a meeting application in full screen and the cursor in its chat, a suggestion appears above it, and every key still goes to the chat.
- [ ] Each hotkey works while the meeting application is in front, and it stays in front.
- [ ] "Say this in English": typing with a Vietnamese input method reaches the field; after Enter or Esc the next key goes to the meeting application.
- [ ] The status line names who receives the text during the whole session.
- [ ] After your first sentence, the status line reads "microphone hears you".
- [ ] Muting the input in System Settings shows an amber warning within 5 seconds, and the captions go on.
- [ ] A headset connected during the call becomes the microphone within 3 seconds.
- [ ] Your own answer removes the suggestion.
- [ ] In a real call with headphones, the first words after a question are readable while you still think, and nothing appears while others talk to each other.
- [ ] After Stop, the notification opens the recap; every decision and promise in it was really made.

## Menu bar app

- [ ] `uv run li app` shows the menu bar item and no Dock icon.
- [ ] Start and Stop from the menu work; the new session appears under Recent sessions and opens from there.
- [ ] Changing the source and the microphone in the menu applies to the next session.

## Failover

Configure `endpoints = ["gpu", "local"]` with the GPU engine behind the SSH tunnel.

- [ ] A session starts on the GPU engine: the status reads `live on gpu`.
- [ ] Close the tunnel (Ctrl-C in its terminal) in the middle of a sentence.
  Within 10 seconds the status reads `reconnecting`, then `live on local (fallback)`.
- [ ] The sentence that was being spoken appears in the transcript once, and no sentence appears twice.
- [ ] Open the tunnel again: the session stays on `local` until it ends.
- [ ] The next session starts on `gpu` again.
- [ ] With both endpoints down (tunnel closed and `endpoints = ["gpu"]`), the status reads that captions are interrupted, and the session continues once the tunnel is back.

## Measurements

These need the reference hardware and real models; see [evaluation.md](evaluation.md) for what each one checks.

- [ ] Contract suite against the `mac` engine: start `HF_HUB_OFFLINE=1 uv run li engine --profile mac --port 18765`, then `LI_ENGINE_URL=ws://127.0.0.1:18765 LI_CONTRACT_SAMPLES=eval/cache/fleurs uv run pytest tests/contract`.
- [ ] Contract suite against the `gpu` engine through the tunnel: `LI_ENGINE_URL=ws://127.0.0.1:9443 LI_ENGINE_TOKEN=<token> LI_CONTRACT_SAMPLES=eval/cache/fleurs uv run pytest tests/contract`.
- [ ] Translation check set with the real models: `uv run li eval cases --profile mac` on the Mac, and `uv run li eval cases --profile gpu` on the GPU server.
- [ ] Latency through the complete client, for `mac` and for `gpu`: `uv run li eval run --client`, then `uv run li eval check` on the report.
- [ ] The copilot by voice, on the `mac` engine with Ollama running for the translation: `uv run li eval copilot --voice --model <the model you use>` passes its limits.
- [ ] Soak, 3 hours, for `mac` and for `gpu`: `uv run python scripts/soak.py --minutes 180`.
- [ ] Privacy with the default configuration: `uv run python scripts/check_privacy.py session --file <a public sample>` reports only loopback destinations and no audio file.
- [ ] Privacy with the GPU endpoint: the same command with `--config <the GPU configuration>`, then `uv run python scripts/check_privacy.py find-audio --since <the printed time>` on the GPU server.
- [ ] Privacy offline: turn off Wi-Fi and Ethernet and run the default-configuration command again; the session completes.
