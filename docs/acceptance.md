# Manual acceptance checklist

This checklist covers what automated tests cannot: real capture, real meeting applications, the live app on a real screen, and a real failover.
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
  Vietnamese captions appear in the terminal while the video plays.
- [ ] Application source: run `uv run li apps`, then `uv run li start --source app:<the browser's name>` with the same video.
  Captions appear; a sound from another application (for example a notification) does not appear in the captions.
- [ ] Connect or disconnect headphones while the video plays: captions continue within a few seconds, and the transcript shows a short gap at that moment.
- [ ] The English text is punctuated and capitalised like normal sentences.
- [ ] A name or term that recurs in the video is translated the same way each time.
- [ ] Stop with Ctrl-C, then `uv run li open`: the transcript has the English text, the Vietnamese text and no gaps except where the video was paused, and every segment's source is `system`.

## Meeting applications

For each application, start a test call, run `uv run li start --mic`, and speak a few sentences while the other side speaks too.

| Item | Zoom | Google Meet | Microsoft Teams |
| --- | --- | --- | --- |
| The other side's speech is captioned | [ ] | [ ] | [ ] |
| Your own speech is captioned, as source `mic` in the transcript | [ ] | [ ] | [ ] |
| With headphones, the other side's speech does not appear twice | [ ] | [ ] | [ ] |
| The meeting audio sounds normal to both sides | [ ] | [ ] | [ ] |

## Live app

Use invented notes and a test call with someone who agreed to it, or a public video with questions.
The app needs macOS 26 or newer.

- [ ] `uv run li app` builds the app once, installs it in the `Applications` folder of your home directory and opens it; the second time it opens without a build.
- [ ] Before the first agreement, the start button names the agreement, and the page says who receives the text; nothing listens before it is pressed.
- [ ] macOS asks for the microphone and for screen and system audio recording; without the second one, a banner leads to the right settings.
- [ ] Start, Pause, Resume and Stop work: the microphone sign of macOS is on only while the app listens, and the page shows each state.
- [ ] After Stop, the saved transcript opens from the app and is listed by `uv run li sessions`.
- [ ] Some seconds after Stop, the recap opens from the app; every decision and promise in it was really made, and the copied draft message can be pasted.
- [ ] `uv run li app <notes>` starts to listen at once with these notes.
- [ ] The window stays above a meeting application in full screen and on every desktop space.
- [ ] Control Option H gives a suggestion while the meeting application is in front, and it stays in front.
- [ ] Control Option E brings the cursor into the field; a Vietnamese input method works there, and Enter gives the English sentence.
- [ ] With loudspeakers, the client's words appear once.
- [ ] Connect or disconnect a headset during the call: the client's and your own words go on after a few seconds without a click.
- [ ] While the Mac gives no sound of the client, a banner says so; when the sound is back, the banner leaves by itself.
- [ ] Close the window during a call: the transcript is saved, and Activity Monitor shows neither the app nor a process that it started.

## Call screen

These items need no call, no microphone and no model: the page plays an invented call of about 5 minutes.
Open it in Safari from the folder of the project, and give the window the size of the app, 440 by 760 points:

```bash
open -a Safari "file://$PWD/src/live_interpreter/client/live/page/index.html?demo"
```

`&speed=4` at the end of the address plays faster, and `&at=200` begins at that second.
The times below are minutes and seconds of the invented call.

- [ ] Before the first words, the conversation says "Chưa nghe thấy khách nói." and the dark place says "Câu nên nói hiện ở đây, đổi theo lời khách."
- [ ] Quick turns (0:00 to 1:00): each turn is a message of its own, the client on the left and you on the right, in the order in which they were said; your answer never stands below the next question.
- [ ] A long explanation (1:00 to 2:00) is shown as several messages that end where sentences end.
- [ ] From 0:45 on, 5 or more messages are in view without scrolling.
- [ ] The newest message of the client shows its English under the Vietnamese; earlier ones show Vietnamese only, and a press on one shows its English.
- [ ] While the client speaks, the newest part of the meaning is lighter and gets its full colour in the same place; at 4:03 a message says "(một câu không dịch được)" and keeps its English.
- [ ] While the newest message grows, the messages above it stand still as long as there is free room below it.
- [ ] The dark place with the words to say keeps its position and its size during the whole call, and its second line quotes the words of the client that it answers.
- [ ] A warning has its own title, the warning colour and a reason at the lower edge of the place: a promise at 2:05, a misunderstanding at 2:39, a contradiction with the notes at 3:20.
- [ ] After your own answer the words in the place turn weak and the title reads "Chưa có câu mới".
- [ ] At 3:00 and at 4:50 the place reads "Đang nghĩ câu trả lời" and keeps the last words, weak, until new ones come.
- [ ] At 2:25 the mark beside an earlier message turns to the accent colour; a press shows the late answer below that message, and the words to say do not change.
- [ ] Scroll up: the text stands still while the call goes on, the button reads "Có lời mới", and one press shows the newest words again.
- [ ] At 3:43 a banner says that the client's sound is lost, the sign of the state turns amber, and the words that were heard by the microphone have a broken outline; at 4:01 and at 4:09 the banner names a model that cannot be reached and words that are late.
- [ ] At 4:28 the top row changes its colour and reads "Đã tạm dừng, micro tắt", and "Nghe tiếp" is the strongest button.
- [ ] With a window 340 points wide, the conversation and the words to say are both in view and no text overlaps.
- [ ] With a window 900 points wide and 380 points high, the conversation is on the left and the words to say are on the right, with their lower edges in one line.
- [ ] All of this reads well in the dark appearance too.

In a test call with the app:

- [ ] The same screen appears, and a sentence of yours that is recognised late stands above the words that the client began after it.

## Meeting copilot

These items are about the terminal, `uv run li start --copilot <notes>`.
Use invented notes and a public video with questions, or a test call with someone who agreed to it.

- [ ] The session begins with the name of who receives the text.
- [ ] After your first sentence, the terminal prints "microphone hears you".
- [ ] Muting the input in System Settings prints a warning within 5 seconds, and the captions go on.
- [ ] A headset connected during the call becomes the microphone within 3 seconds.
- [ ] Your own answer removes the suggestion.
- [ ] In a real call with headphones, the first words after a question are readable while you still think, and nothing appears while others talk to each other.
- [ ] After Ctrl-C, the terminal names the recap; every decision and promise in it was really made.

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
- [ ] Latency and accuracy, for `mac` and for `gpu`: `uv run li eval run`, then `uv run li eval check` on the report.
- [ ] The live app by voice, on an idle Mac: `uv run li eval copilot --voice --model <the model you use>` passes its limits.
- [ ] Soak, 3 hours, for `mac` and for `gpu`: `uv run python scripts/soak.py --minutes 180`.
- [ ] Privacy with the default configuration: `uv run python scripts/check_privacy.py session --file <a public sample>` reports only loopback destinations and no audio file.
- [ ] Privacy with the GPU endpoint: the same command with `--config <the GPU configuration>`, then `uv run python scripts/check_privacy.py find-audio --since <the printed time>` on the GPU server.
- [ ] Privacy offline: turn off Wi-Fi and Ethernet and run the default-configuration command again; the session completes.
