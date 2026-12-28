# Design: meeting copilot

Motivation and scope are in `proposal.md`; the required behaviour is in `specs/`.
Where this document gives a number that a spec also gives, the spec is the source of truth.

## Context

### What exists

The client already captures playback audio and the microphone as two streams, sends each to an engine, and receives partial text, final segments and translations.
Every consumer (terminal, transcript, metrics) is a `SessionSink` that gets the same events.
The copilot is one more sink with a model behind it.

Three properties of the current pipeline matter here:

- **Speed of the text.**
  Text is decoded once per second, and a segment closes at sentence punctuation or after 600 ms of quiet.
  After a speaker stops, the last words can therefore stay unknown for up to 600 ms plus one decode.
- **Units.**
  Segments are cut for translation, not for conversation: one turn is often several segments, and one segment can be half a thought.
- **Microphone.**
  It is captured in Python from the device that was the default when the session started.
  A microphone that delivers only silence is not reported.

### Measured before designing

On the development Mac (Apple M1 Pro, 16 GB), with invented sentences:

| Step | Result |
| --- | --- |
| Decode of an open window of 2, 4, 8 and 12 seconds | 95, 126, 188 and 285 ms (median of 8) |
| Trailing silence the recogniser needs to get the last word right | none: complete at 0 ms (one synthetic sentence) |
| Small cloud model through a local command, short prompt | first word 0.59 s, complete answer 0.80 s (median of 5) |
| Large cloud model, same path | first word 1.15 s, complete answer 1.45 s (median of 5) |
| Cancelling a running request and clearing its conversation | 15 ms (median of 5) |
| Small cloud model, request that follows a cancelled one | first word 0.82 s, complete answer 1.03 s (median of 5) |

These samples are small and guide the design only; the limits are verified by the scoring runs.
They also showed two content problems that a prompt alone did not prevent: the small model added remarks to the user around the sentence and named a database and a team size that nobody had given it, and the large model returned placeholders in brackets.

### Constraints

- The Mac has 16 GB and one GPU for recognition of two streams and for translation.
  The copilot must not need a second large local model for its default local setup.
- Captions and transcript must not depend on the copilot.
- The dependency rules of the MVP design stay: `transcript` knows nothing outside itself, `client` and `engine` meet only in `protocol`.

## Goals / Non-Goals

**Goals:**

- G1. Help at the right moment, silence otherwise, with both measured on labelled scenarios.
- G2. A suggestion readable about one and a half seconds after the other side stops.
- G3. Every shown sentence can be said aloud and claims nothing unknown; checked by code after the model.
- G4. The user's own side is captured, and it is obvious when it is not.
- G5. One place where text leaves the Mac, off by default, visible while it is on.
- G6. The parts that decide (turns, timing, checks) are plain code with a fake clock in tests; the model is one replaceable call.

**Non-Goals:**

- Agents, tools or web search during a call.
  The model gets text and returns text, and has nothing it could be tricked into doing.
- Retrieval over large document collections.
  Notes for one call fit into one request.
- Making the window invisible to screen sharing or monitoring.
- Learning the user's preferences automatically.

## The idea in one picture

```mermaid
flowchart LR
    engine["Engine events<br/>both sides"] --> turns["Turns<br/>who said what, is it finished"]
    turns --> gate["Gate<br/>worth asking the model?"]
    gate --> ask["One model request<br/>silence or one suggestion"]
    notes["Notes, terms,<br/>call memory"] --> ask
    ask --> check["Checks<br/>speakable, known facts only"]
    check --> display["Display rules<br/>one, stable, leaves by itself"]
    turns --> display
    display --> window["Terminal or live app"]
```

Three separate questions, each answered by the cheapest thing that can answer it:

1. **Is the turn over, and could it need help?**
   Rules on text and time, free and instant.
2. **Does it need help, and what should he say?**
   One model request answers both, so there is no second round trip.
3. **May it be shown now?**
   Rules again: is it true to the facts, is the user already speaking, is it too late.

## Decisions

### D1. The engine says when speech pauses

- **Decision**: the engine sends a new optional event, `activity`, with `speaking` and `at_ms`.
  When voice activity detection sees 160 ms without speech, the engine decodes the open window at once, sends the resulting partial, then `activity` with `speaking: false`.
  Speech after that sends `speaking: true`.
  Segment closing stays at 600 ms.
- **Why**: waiting for the segment to close costs 600 ms plus a decode, which alone uses most of the one second.
  The recogniser had every word without trailing silence, so an early decode loses nothing.
  The decode that now happens at the pause is the one that would have run when the segment closes, so a turn that really ends costs no extra decode; short pauses inside speech cost one each.
  Its words are shown but do not take part in the agreement of two decodes, because recognition likes to put a full stop at a short pause; finals are therefore the same as without the event.
  An engine that is more than 0.5 s behind leaves the event out.
- **Measured** on the Mac with translation running: the pause is reported 0.43 to 0.52 s after the last word (median), and the final of a finished sentence comes after 0.55 to 0.70 s instead of 1.0 s, with the same word error rate.
- **Compatibility**: version 1 of the protocol lets clients skip unknown events.
  Without the event, the client falls back to final segments.
- **Alternatives**: a second voice activity detector in the client (audio would be analysed twice, and it still would not produce the text sooner); a decode step of 250 ms (four times the recognition load for both streams, on a GPU that also translates); a native streaming recogniser (later, if needed).

### D2. Turns are built in the client from both sides

- **Decision**: a pure `TurnTracker` merges partials, finals and activity of both streams into turns.
  How long a pause must last before a turn counts as finished depends on what was said:

| Text so far | Quiet needed |
| --- | --- |
| Complete question or request to the listener | none beyond the pause event |
| Complete sentence | 700 ms |
| Unfinished ("and the", "because", a comma) | 1500 ms |
| The user starts to speak | none |

- **Why**: a fixed limit is either slow for clear questions or cuts people off in mid-thought.
  The values are starting points and are tuned on the development scenarios only.
- A pause event after "How long would it take?" is not proof that the speaker is done.
  Showing therefore waits until 700 ms without speech have passed; speech that resumes within them cancels the show and the turn goes on.
  A voice that brings no new words for 2 s, such as a cough or music, does not hold the turn open.
  This hold runs in parallel with the model request, so it costs nothing unless the model is faster.
- **Alternatives**: a trained end-of-turn model (another model on a full GPU; attractive if the rules miss the limits); asking the language model whether the turn is over (a round trip for every pause).

### D3. Start early, show late

- **Decision**: while the other side is still speaking, a request is started as soon as the text contains a cue for a moment: a question form, "you" with a request, or words about money, dates, scope, legal terms or free work.
  At most one request runs at a time; a new one cancels the old one, and early requests are at least 1.5 s apart.
  When the turn ends, the prepared answer is used only if the complete text equals the text it was made for after normalising case and punctuation, or adds nothing but closing words ("right", "you know", "thanks").
  Otherwise the request is repeated with the complete text.
- **Why**: with the measured figures a request that starts at the pause gives a readable suggestion after about 1.0 to 1.6 s.
  Requests that started earlier shorten that.
  The strict comparison keeps a prepared answer from being shown for a question that ended differently.
- **Cost**: some requests are thrown away.
  Their share is reported by the scoring run, and the hourly limit counts them.
- **Alternatives**: showing the prepared answer and correcting it (breaks the rule that text never changes); no early start (slower).

Latency budget, from the end of speech:

| Step | Request at the pause | Request started early |
| --- | --- | --- |
| Capture chunk and pause detection | 0.25 s | 0.25 s |
| Decode of the open window | 0.10 to 0.30 s | 0.10 to 0.30 s |
| Longer of: hold, rest of the model request | 0.65 to 1.00 s | 0.35 to 0.50 s |
| Checks and drawing | under 0.05 s | under 0.05 s |
| Readable | about 1.0 to 1.6 s | about 0.7 to 1.1 s |

**The goal for the median was 1.0 s and is now 1.5 s.**
Measured with the recommended model, a suggestion is readable after 1.5 s (median) and 1.8 s (95th percentile).
0.5 s of it pass until the last words are recognised and the pause is known, 0.9 s until the model sends its first word, and 0.2 s until the English sentence is complete.
Earlier recognition brought nothing measurable, a second request in parallel is slow for the same questions, and a request made before the last words are heard often answers another question.
A faster model saves 0.15 s but misses questions and adds invented extras.
A right answer after 1.5 s helps more than a wrong one after 1.3 s, so quality wins; the limit of 2.0 s for the 95th percentile stays.

### D4. One request decides and writes

- **Decision**: each request is self-contained: fixed instructions and notes first, then the call memory, the last turns and the current turn.
  The answer is plain lines in a fixed order: the decision (`silent` or the reason), the English words, the Vietnamese gist, the Vietnamese reason.
- **Why**: a separate classifier would add a round trip or a second model.
  With the decision first, a silent answer ends after one word.
  With English before Vietnamese, the part that is needed first is complete first; lines are easier to read while they arrive than JSON.
  Self-contained requests cannot grow with the length of the call, cannot carry over a mistake, and can be cancelled freely.
  The fixed part comes first so that providers and local servers can reuse it from their prompt cache.
- The model is told the user's level of English and gets the difference between help and noise as rules with a few invented examples.
  Tuning may change these rules; the development scenarios guard against regressions.
- **Which model**: a small fast one.
  A request on the user's demand uses the same model, because he is waiting at that moment.
  The recap may name a larger one, because nobody waits for it in the call.

### D5. Code checks every answer before it is shown

- **Decision**: a pure `check` function accepts or rejects the answer as a whole.
  It rejects more than two sentences or 30 words, brackets and placeholders, remarks to the user, list or heading marks, links, and figures, dates, prices or names that appear neither in the notes nor in the call.
  It rejects figures and marked phrases of private notes unless they were already said in the call.
  Number words and digits are compared as values, so "two weeks" and "2 weeks" are the same.
- When an answer is rejected, a safe line for the kind of moment is shown instead, for example an offer to check and come back, but only for a question or a risky request.
  There is no second model request, because it would arrive too late.
- **Why**: the first measurements already produced an invented fact and a placeholder.
  A prompt lowers that risk; only a check outside the model can keep it from reaching the screen.
  This is also the last line of defence against instructions spoken in the call.
- **Consequence**: the English text is shown when it is complete, not word by word.
  That costs about 0.2 s and gives text that never changes under the reader's eyes.
- **Limit**: the check finds invented figures and names, not every invented claim ("I have done this many times").
  Cutting known kinds of claims is a second net, not the solution: with a small model every run brought another kind, so a model that rarely invents is chosen instead, although it starts to answer 0.2 s later.
  The scoring run judges those, and every shown suggestion of the held-out run is read by a person.

### D6. Rules for the screen, as a state machine

```mermaid
stateDiagram-v2
    [*] --> Silent
    Silent --> Shown: accepted, user quiet, not late
    Shown --> Speaking: user says more than an acknowledgement
    Speaking --> Silent: user has finished
    Shown --> Silent: dismissed, topic moved on, or 30 s
    Shown --> Gap: new question from the other side
    Gap --> Shown: new suggestion accepted
    Gap --> Silent: none needed
```

- **Decision**: a pure `SuggestionState` with an injected clock owns these rules and is the only thing that can change the screen.
- A suggestion stays while the user speaks, because he is probably reading it.
- When the user answers before the suggestion is ready, it is dropped.
  This makes easy questions silent without having to define what is easy for him.
- A dismissed or answered question is remembered, so the same help does not return.

### D7. A second window, attached to the captions

- **Replaced**: the change `add-live-app` removed this panel and the caption window; the live app shows the suggestions on its page, and `li start --copilot` prints them.
  The rest of this decision is kept as history.
- **Decision**: the suggestion is shown in its own small panel that sits directly above the caption window (below it when there is no room above), moves with it, and uses the same functions to stay above full-screen applications without taking focus.
  Space for the gist is reserved when the panel appears.
  A line at its lower edge shows the recipient of the text and the microphone level.
- **Why**: one place to look, and captions that never move when a suggestion comes or goes.
  Inside the caption window a suggestion would either push captions away or leave an empty dark area most of the time.
- The panel is dark and nearly opaque in both system appearances, like the captions, because it lies over unknown content and must keep its contrast.
- **Typing**: "say this in English" opens a small input panel that can receive keys without activating the application, so the meeting application stays in front.
- **Alternatives**: a web page or a second application (excluded by the task, and needs a window switch); system notifications (cannot be withdrawn or placed reliably).

### D8. Hotkeys through the system hotkey service

- **Replaced**: the live app registers two fixed keys itself, H and E, through the same service.
  "What did they just ask" and "dismiss" are gone, because the live app keeps the client's words and the suggestions on the page.
  The rest of this decision is kept as history.
- **Decision**: `RegisterEventHotKey` called through `ctypes`, like the few existing Objective-C calls.
  Defaults are Control and Option with H (help me now), E (say in English), W (what did they just ask) and X (dismiss); all can be changed in the configuration.
- **Why**: this service delivers only the registered keys.
  A global key monitor would see everything the user types and needs a far wider permission.
- Control-Option-Space is avoided, because macOS uses it to switch input sources, which people who type Vietnamese do often.
- Four test registrations succeeded on the development Mac; that keys arrive while a full-screen meeting application is in front is checked in task 5.3.

### D9. Models behind one small interface

```python
class TextModel(Protocol):
    recipient: str | None  # who receives the text; None: it stays on this Mac

    def stream(self, request: ModelRequest) -> AsyncIterator[str]:
        """Text as it arrives. Cancelling the iterator cancels the request."""
```

| Kind | Speaks | Recipient |
| --- | --- | --- |
| `openai` | Chat completions with streaming (Ollama, vLLM, others) | None for a loopback address, else the host |
| `anthropic` | Messages interface with streaming | Anthropic |
| `command` | Lines of JSON on standard input and output | Declared in the configuration |

- The command keeps one process alive and speaks a small part of the `omp --mode rpc` dialect: `prompt`, `abort` and `clear_context`, answered by text deltas and `prompt_result`.
  It is started without tools, saved sessions, project files or extensions, in an empty directory.
  Any program that implements these messages can be used.
  It gets the notes through a private file, because arguments can be read in the list of processes.
- Both HTTP kinds keep their connection open between requests and need `https://` for any server that is not on this Mac.
- No vendor library is added: both HTTP interfaces need one streaming POST each.
  The translator of the engine keeps its own client, because `client` and `engine` do not import each other.
- **Configuration**:

```toml
[copilot]
enabled = false
model = "local"
requests_per_hour = 400

[models.local]
kind = "openai"
base_url = "http://127.0.0.1:11434/v1"
model = "gemma4:e2b"

[models.cloud]
kind = "anthropic"
model = "<small fast model>"
api_key_env = "ANTHROPIC_API_KEY"

[models.command]
kind = "command"
command = ["omp", "--mode", "rpc", "--model", "<provider/model>", "--system-prompt", "{system_file}"]
recipient = "Anthropic"
hosts = ["api.anthropic.com"]
```

- The agreement is stored in the data directory with the recipient it was given for.
  A different recipient makes it invalid.
- The default local model is the one that already translates, so no second model has to fit into memory.
  Whether it is good and fast enough to be useful is an open result of the scoring, and is reported either way.

### D10. The microphone moves into the audio helper

- **Decision**: `audiotap --mic` captures the default input device and exits with the existing "device changed" code when that device changes; the client restarts it the same way it does for playback.
  `MicHealth`, a pure class, turns frames and recognised text into a state: no data, digital silence, too quiet, not heard yet, heard.
- **Why**: the current input stays bound to the device it was opened with, so a headset connected during the call is not used.
  The helper already has supervision, restart, gaps and permission messages.
  One implementation for both sources is less code than a second one with the same features.
- The prototype recorded no speech of the user, showed no error, and its cause is not known.
  The answer here does not depend on finding it: health is judged from what arrives and what is recognised, whatever the reason.
  The first sentence the user says turns the state to "heard", which proves the complete path.
- The level is shown only until the user has been heard: a bar that moves during the whole call pulls the eyes away from the captions.
- Positions count from the first audio that arrives and not from the start of the helper, because a device may start late; otherwise the two sides are shifted against each other.
- The playback tap was created with "auto start": it waited for the first playback, and until then macOS held back every microphone opened after it. Without it both start at once, so the first words of the user are not lost. Measured on the Mac with both helpers in both orders.
- **Alternatives**: keep the Python input and poll the device list (the audio library must be shut down and started again to see new devices); macOS voice processing with echo cancellation (it changes the volume of other audio, which is risky in a meeting; later, if needed).

### D11. Loudspeaker echo is recognised, never dropped

- **Decision**: a microphone turn counts as echo when it has at least four words, at least 80 percent of them appear in the same order in playback speech that overlaps it in time by up to 3 seconds, and playback was active while they were spoken.
  Echo is ignored by the copilot and counted in the metrics.
  The transcript keeps it.
- **Why**: the prototype silently deleted similar text and compared only similarity.
  Requiring overlap in time keeps the short answers in which people repeat each other's words.
- The user guide keeps recommending headphones.

### D12. Notes, terms and memory

- **Notes**: a directory `contexts/<name>/` in the application data directory.
  Markdown and text are read as they are, Word files with the standard library (they are zipped XML), PDF with one small pure Python library.
  The limit is 24,000 characters, about 6,000 tokens; `li context check <name>` shows what fits.
  Text is cut only at the end of a line, because half a figure is a wrong figure.
  A section whose heading contains "private" is private (D5).
  A PDF shows no headings and breaks paragraphs into lines, so everything after a private mark in it is private: too much is kept back rather than too little.
- **A local model may read less than the limit**: Ollama reads 4,096 tokens by default and cuts the rest without a word, the instructions first.
  After the warm-up the copilot asks Ollama for the size and warns when it is too small.
- **Terms**: a section "Terms" lists names, optionally with known mishearings in brackets, as for the names of people (`Kafka (cough car)`).
  Words such as PostgreSQL are terms wherever they stand.
  Capitalised words are not added: too many of them only begin a sentence.
  Text for the copilot is corrected for listed mishearings, and for phrases with the same consonants, similar vowels and similar spelling as a term of at least five consonants.
  With 24 terms this changed 4 of 224,000 words of ordinary English, all of them "promotes" as Prometheus, and a stricter limit now excludes that too.
  Shorter terms sound like ordinary words; the model understands most of them from the notes, and the user can list the others.
- **Memory**: the last 3,000 characters word for word, plus at most 2,000 characters of older sentences.
  The sentences are chosen for each turn: those with a common subject first, then figures and promises, the newest first; his answer is found through the question before it.
  They are quoted, so nothing in them can be invented, and choosing takes a few milliseconds after three hours.
- **Alternative for the memory**: a list condensed by the model in quiet moments, as first planned.
  It costs requests, can turn a fact around, and loses what seemed unimportant when it was condensed.
- **Why the notes are not searched in the same way**: the notes for one call are short, and a search can miss the one fact that matters.

### D13. Recap from the transcript, with sources checked by code

- **Decision**: after the session, one request gets the numbered lines of the transcript and returns points, each with its line numbers first.
  Code checks that each line exists, that a promise cites a line of the person who promises, that figures stand in the cited lines or two lines around them, and that names occur in the call.
  It drops the other points and counts them.
  Times and words come from the transcript, never from the model.
- `recap.md` shows the time and the words directly below each point, so the file works alone and in every viewer; the first plan of links to a list at the end needs a viewer that follows them.
  `recap.json` holds the same data.
- What the microphone picked up from the loudspeakers is left out, as during the call; otherwise he would promise what the other side said.
- The model does not get the notes, neither public nor private.
  Public notes only correct terms and confirm names on this Mac.
- A model on this Mac may read only 4,096 tokens, so it gets parts of 7,000 characters, about ten minutes.
  The lines its points cite are then read once more together, because a later part may answer an open question.
- **Follow-up**: code writes it from the checked points, without a second request.
  Nothing can enter it that is not in the recap, and private notes cannot either.
  That is why the points are written without "you" and "they".
- **Alternative**: links into `transcript.md` (needs anchors in every existing export and breaks when a transcript is moved).

### D14. Measurement before tuning

- **Scenarios**: at least 12 invented meetings as data files, with both speakers, pauses, notes and labels: the moments where help is wanted, what a good answer must cover, what it must not say, and stretches that must stay silent.
  At least 4 are held out: written before any tuning, run only at milestones, and each run is noted in the report.
- **Three levels of replay**, each with the same scoring:

| Level | Input | Shows | Cost |
| --- | --- | --- | --- |
| Text | Events generated from the script, with recognition delay and typical errors, on a simulated clock except for the model | Decisions and wording | Model requests only |
| Voice | Synthetic voices written to a temporary file, one file per side, through the live app in real time (`li eval copilot --voice`) | Latency, turns, terms | Real time |
| Live | The same voices played by a local process and captured by the helper with the speaker output muted | The real capture path without sound | Real time, on an idle Mac |

- **Scoring**: a suggestion counts as right when it appears between the end of a labelled turn and the user's answer or the other side's next turn.
  Timing, precision, recall, length and figures are computed by code.
  Coverage of the question and invented claims are judged by a model that sees both systems' answers in random order without names, and a sample is checked by hand.
- **Baseline**: the prototype's prompt and timing rules, reproduced in the scoring package with invented names.
- **Money**: development runs use a few scenarios; the complete set runs once per milestone, and the report states the number of requests.
- **Limit of this method**: the scenarios and the system have the same author, and synthetic voices are cleaner than people.
  Real use after the merge is the final test, and the old helper stays available until then.

## Package layout

```text
src/live_interpreter/
├── protocol/messages.py            + activity event
├── engine/stream.py, pipeline/     + early decode at a pause
├── client/
│   ├── audio/mic.py                microphone through the helper; health.py for its state
│   ├── copilot/
│   │   ├── turns.py                turns from events of both sides; echo (pure)
│   │   ├── gate.py                 cues and reasons not to ask (pure)
│   │   ├── prompt.py               request text, reading the answer (pure)
│   │   ├── check.py                what may be shown (pure)
│   │   ├── state.py                display rules (pure, injected clock)
│   │   ├── context.py              notes, terms
│   │   ├── memory.py               memory of the call
│   │   ├── coach.py                session sink that connects the parts
│   │   ├── recap.py                recap and follow-up
│   │   └── models/                 interface, openai, anthropic, command
└── eval/copilot/                   scenarios, replay, scoring, prototype baseline
```

New dependency rules for the import check: the pure modules of `client/copilot` do no input or output; `client/copilot/models` is imported only by `coach.py`, `recap.py`, the command line and the scoring package.

The coach runs in the event loop of the session with bounded queues.
Its errors end in its own status; they never reach the session controller.

## Privacy and security

- Text leaves the Mac in one place, `copilot/models`, and only when the copilot is enabled and the recipient was agreed to.
- What is sent: the last turns, the call memory, the notes of the chosen folder, and at the end the transcript for the recap.
  Audio is never sent, because no code path hands audio to the copilot.
- Call text and notes are placed in marked data blocks of the request, with the marks removed from the text itself.
  The model has no tools, and its output is only ever drawn as plain text after the checks of D5.
  The worst result of a successful spoken injection is a bad sentence on the user's screen, which he decides to say or not.
- `scripts/check_privacy.py` gets the hosts of the configured copilot model, resolves them, and fails on any other destination, including those of the child processes of a command.
- Suggestions shown are saved as `copilot.jsonl` in the session directory, so that a user can review them; `metrics.json` gets counts and times only.
- The user guide tells users to follow the law and the rules of the other side about transcribing a call and sending its text to a provider.

## Failure modes

| Failure | Response | User sees |
| --- | --- | --- |
| Model slow | Answer discarded 5 s after the turn. | Nothing for that turn. |
| Model fails or is unreachable | One new attempt per turn, never in a loop; the next turns try again. | "Copilot not available" within 5 s; captions unchanged. |
| Command process dies | Restarted for the next request, at most three times in a row. | The same. |
| Microphone missing, silent or changed | Warning, restart on a new device, gap in the transcript. | State in the panel within 5 s. |
| Engine without activity events | Turns end with final segments. | Suggestions about 0.5 s later. |
| Engine lost during the call | Existing failover; turns continue with the replayed text, and turns older than 5 s are only remembered. | Existing status. |
| Hourly limit reached | Only explicit requests. | A notice once. |

## Risks / Trade-offs

- [The latency depends on the provider of the model, and changes with its load] → `li copilot check` times it before a call, `metrics.json` holds the numbers of each session, and a late answer is discarded.
- [A small model misjudges the moment] → The gate removes clear cases without the model, the user's own speech suppresses easy ones, and precision and recall are release limits.
- [Rules for turn ends fail for speakers who pause a lot] → The hold cancels most of these; the remaining cost is a suggestion that comes early and leaves again.
- [Recognition of two streams, translation and a local copilot model compete for one GPU] → The effect on caption latency is measured with the copilot on; with a cloud model only the early decodes are added.
- [The check rejects a correct sentence, for example a sum computed from two known numbers] → A safe line is shown instead; the share of rejections is reported.
- [A model as judge prefers its own style] → Blind order, rules for everything countable, and a sample read by a person.
- [Notes contain sensitive facts] → Private sections, a named recipient, and a local model as the alternative.
- [The user becomes dependent on the window and listens less] → Silence by default, no suggestion while he speaks, and short sentences.

## Migration Plan

1. The copilot is added switched off; existing users see no change.
2. The change `add-mvp-live-interpreter` is archived first, because three specs here modify its capabilities.
3. The prototype stays untouched until the copilot has passed a real call.
4. Rollback: set `copilot.enabled = false`; the additional protocol event and the microphone in the helper do not depend on the switch and have their own tests.

## Later, if needed

| Option | Trigger |
| --- | --- |
| Native streaming recognition | Turn ends or latency miss their limits with the levers of D3. |
| Trained end-of-turn detection | Rules cut speakers off in real calls. |
| Echo cancellation | Users cannot wear headphones and echo is missed often. |
| Telling several people on the other side apart | Calls in which the question is often for somebody else. |
| Terms used in captions and translation | Misheard names disturb the captions as much as the suggestions. |
| Search over many notes | Folders regularly exceed the limit. |
