# Proposal: meeting copilot

## Why

Captions tell a Vietnamese speaker what was said in an English meeting; they do not help with the harder half, which is answering in time.
A private prototype that suggested replies was useful on a real 55-minute call, and the numbers of that call show what has to change:

- 348 suggestions, one every 7.7 seconds (median), 22 words each on average, and 125 warnings.
  Nobody can listen, read that and speak.
- 137 of 347 suggestions came less than 6 seconds after the one before.
- 536 pieces of speech from the other side were recorded and none from the user, so the prototype never knew what had already been answered, and nothing on screen said so.

The product problem is therefore the moment, not the answer: say nothing by default, and when a reply is needed, show one short sentence the user can say aloud, soon enough to say it.

## What Changes

- Decide at each turn of the conversation whether to show anything.
  A suggestion appears for a question or request to the user, a risky ask, a misunderstanding, a contradiction with known facts, or when the user asks for help.
- Work with real turns instead of recognition fragments, and start preparing while the other side still speaks, so that a suggestion is readable about one and a half seconds after the turn ends.
- Show one suggestion at a time: one or two short sentences of simple spoken English with a small Vietnamese gist.
  It never changes while it is shown and goes away when it is no longer needed.
- Add global hotkeys for "help me now", "say this in English", "what did they just ask" and "dismiss", without leaving the meeting application.
- Use notes the user prepared per person or project, a running memory of the call, and a list of names and terms that corrects misheard words.
- Capture the user's own side reliably, and show within seconds when the microphone is missing or silent.
- After the call, write a recap with decisions, promises of each side, open questions and a draft follow-up message, each point linked to the transcript.
- Add access to a text model behind one small interface: a local model, a cloud model, or a local command.
- **BREAKING** for the privacy promise, only when the user opts in: with the copilot switched on and a cloud model chosen, the text of the call is sent to that provider.
  The copilot is off by default, the provider is named before anything is sent, audio is never sent, and with a local model nothing changes.
- Add invented meeting scenarios and a scoring command, so that every claim about usefulness and speed is measured and compared with the prototype's behaviour.

Out of scope:

- Speaking for the user, or any audio output.
- Hiding the application from proctoring, monitoring or screen recording software.
- Phone apps, calendar and customer-database integrations.
- Languages other than English speech with Vietnamese help.
- Telling several people on the other side apart.
- Learning from past calls automatically; the user decides what goes into the notes.

## Capabilities

### New Capabilities

- `suggestion-timing`: when help is offered: turns, the decision to show or stay silent, and the time limits.
- `suggestion-content`: what a suggestion says: speakable wording, coverage of the question, honesty about unknown facts, and resistance to instructions spoken in the call.
- `suggestion-display`: how a suggestion appears and leaves, the hotkeys, and the rule that focus stays in the meeting.
- `meeting-context`: prepared notes, names and terms, and the memory of the running call.
- `meeting-recap`: the recap and the follow-up draft after the call.
- `text-model-access`: opt-in, the disclosure of who receives text, the kinds of model that can be used, and behaviour when a model fails.

### Modified Capabilities

These capabilities are defined by the change `add-mvp-live-interpreter`, which is not archived yet.

- `data-privacy`: call text may go to one named model provider, only after the user switched the copilot on.
- `audio-capture`: the microphone is part of a copilot session, follows device changes, and reports missing or silent input within seconds.
- `interpretation-stream`: the engine reports when speech pauses and resumes, with the text up to that point.

## Impact

- **Code**: a new client package for the copilot, one more window and a hotkey module in the client user interface, a microphone mode in the audio helper, one new event in the stream protocol, and a scoring package next to the existing evaluation.
  Captions, transcript and history keep working unchanged when the copilot is off or fails.
- **Dependencies**: one small library to read PDF notes.
  Model providers are called over plain HTTP or as a local command, without vendor libraries.
- **Data**: notes live in the application data directory; suggestions shown and the recap are saved in the directory of their session.
- **Permissions**: the microphone permission, asked when the copilot is first used.
- **Documentation**: README, privacy documentation and `scripts/check_privacy.py` state and check the new rule in the same pull request that adds the first provider.
- **Cost**: a cloud provider charges for each request; the number of requests is limited and reported per session.
