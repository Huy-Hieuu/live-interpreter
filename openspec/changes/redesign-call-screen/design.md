# Design: a call screen that can be read along

All call text in this document and in the invented call is made up.

## Overview

The user reads the window during a call in looks of one or two seconds.
Each look has one of two questions: "what did she just say?" and "what can I say now?".
The screen is good when both answers are always in the same two places, next to each other, and when nothing that he is reading moves away.

```text
+----------------------------------+
| state  time      client  me  || []|   one quiet row
|                                  |
|  (client, Vietnamese first)      |
|            (my words, English)   |   the conversation, newest at the lower edge
|  (client, newest, with English)  |
|  ......room to grow......        |
| +------------------------------+ |
| | kind of moment    [another]  | |
| | Client: ...end of her words  | |   the words to say: one place, one size
| | English to say, large        | |
| | Vietnamese meaning           | |
| | why it is a warning          | |
| +------------------------------+ |
| [ type Vietnamese            ] ^ |
+----------------------------------+
```

### How the eyes travelled on the old screen

The notes come from a replay of the invented call and of a recorded stream of events on the old page, at 440 by 760 points.

1. The newest Vietnamese grew at the lower edge of the window, at 20 points.
2. When a suggestion came, the eyes jumped about 400 points up to the dark block, where the words stood at 24 points.
3. Older suggestions stood in the same block at nearly the same weight and pulled the eyes; the block changed its height, and the list of the client below it moved.
4. The eyes went back down to the lower edge, where the newest sentence had moved on meanwhile.
5. His own words were one small grey line, so the order of the conversation had to be remembered.

That was two long jumps for each exchange, four text sizes, three blocks whose height changed, and two or three sentences of the client in view.

### What was measured

A script looks at the page every 250 ms, as his eyes do, and compares where each text stands.
The window is 440 by 760 points; "old" is the page before this change with the same events.

| Measure | Invented call, 340 s | Recorded stream, 300 s |
| --- | --- | --- |
| Looks in which the words to say had moved | 0 (old 367) | 0 (old 355) |
| Looks in which the words to say had another size or weight | 0 (old 40) | 0 (old 47) |
| Looks per minute in which Vietnamese of the conversation had moved | 9.9 (old 18.0) | 13.6 (old 27.2) |
| Points per minute that this Vietnamese moved | 525 (old 830) | 623 (old 1305) |
| Texts of the conversation that changed size or weight | 0 (old 108) | 0 (old 110) |
| Times per minute that the newest Vietnamese moved with nothing new below it | 1.9 (old 3.2) | 2.4 (old 4.2) |

Over 20 minutes of the recorded stream, the new screen has 6 whole messages of both sides in view in the middle case, 5 or more in nine of ten looks, and never fewer than 4.
The old screen had 3 sentences of the client in view in the middle case, and his own words only as the one grey line.
The lowest contrast of any text over the whole invented call, light and dark, is 4.76 to 1, for the words that are over; every other text is above 5 to 1.
The counts change by a few from one run of the script to the next; the table is one run.

## Decisions

### D1. A conversation above one docked place for the words to say

- **Decision**: the conversation is a list of messages with the newest at the lower edge, and the words to say stand directly below it in a dark block of one size.
  In a window that is low and wide, or large, the block stands to the right of the conversation, with both lower edges in one line.
- **Why**: the two answers that he looks for are then next to each other, and a look at one keeps the other in the corner of the eye.
  The order is the order of every chat that he knows, so nothing has to be learned.
- **Alternatives**:
  - The words to say on top and the conversation below, newest first (layout B): the reading order is unnatural, and every new word of the client pushes down all that he reads.
  - The suggestion as a draft message inside the conversation (layout C): it has no fixed place, moves with every sentence, and is gone from view after two long turns.

### D2. Sides and colours instead of labels

- **Decision**: the client is on the left in a light message with an outline, he is on the right in a tinted one, and the words to say have the darker tone of his side.
- **Why**: a label on every message is read again in every look; a side is seen without reading.
- **Alternatives**: names before each message (more to read, less room for the words); the old grey line for his own words (the order of the call was lost).

### D3. Messages follow sentences, and the order follows the beginning of the words

- **Decision**: what one speaker says in a row is one message until a sentence ends after 60 letters, with a new message after 240 letters at the latest.
  The brain tells the page when the words of each line began, and the page puts both sides in that order, splitting a message of the client when his own words began in the middle of it.
- **Why**: the recognition closes parts by pauses, which gives many fragments of a few words; one message for each fragment made a look land in the middle of a thought.
  His own words are recognised later than those of the client, so the order of arrival shows his answer below the next question.
- **Alternatives**: one message for a whole turn (a monologue becomes one wall of text that moves as a whole); the order of arrival (wrong for quick turns).

### D4. Vietnamese first for the client, and English only where it helps

- **Decision**: a message of the client shows the Vietnamese meaning on top, larger, and the English below it, smaller.
  Only the newest message of the client shows its English; a press on an earlier message shows it again.
- **Why**: the meaning is what he must understand, and it comes after the English.
  With the meaning on top, English that grows never moves it.
  The English is useful while he hears the same words, and afterwards it only halves the number of messages in view.
- **Alternatives**: English on top (every new English line pushes the meaning down); both languages for every message (3 to 4 messages in view instead of 6).

### D5. One size for the place of the words to say

- **Decision**: the block has a fixed height for a given size of the window.
  The kind of moment is said by a title and by the colour of a mark at the left edge.
  The reason of a warning has its own line at the lower edge of the block.
  Words that are longer than the block scroll inside it, with a soft edge.
- **Why**: a block that grows with its text moves the conversation each time a suggestion comes, which was the largest movement on the old screen.
  The reason of a warning arrives after the English, so a line above the words would push them down.
- **Alternatives**: a height that follows the text (movement); larger words for warnings (the text changes its size while it is read).

### D6. Earlier suggestions wait at their message

- **Decision**: a suggestion that is replaced, or that comes too late, goes behind a small mark beside the message of the client that it was for.
  A press on the mark shows them below that message.
  The mark of a late answer has the accent colour until the next words to say come.
- **Why**: a list of earlier suggestions beside the newest one competes with it in every look, and it is needed in very few of them.
  At its message, an earlier suggestion keeps its meaning: he sees what it was an answer to.
- **Alternatives**: the list of the old screen (competition and movement); to drop them (a late answer is still useful to read).

### D7. Words that are over step back in place

- **Decision**: when he has answered or the conversation has gone on, the words stay where they are, in a much weaker colour, and the title says that there are no new words yet.
  While words are being prepared, the title says so and the last words stay, weaker.
- **Why**: an empty block would be a change of the whole screen twice in each exchange.
  A reader without explanation took words that were only a little weaker for the words to say now, so the step is large: from a contrast of about 15 to 1 down to about 5 to 1.
- **Alternatives**: to clear the block (flicker, and he loses a sentence that he is still saying); to make the words small (he may still be saying them, and text that changes its size is read again).

### D8. Room below the newest message

- **Decision**: a new message of the client gets 44 points of free room below it, which is two lines of meaning.
  It grows downward into this room, and his own next words land there.
  When the room is used up, the conversation moves up by what is needed and the room is given again with the next message.
- **Why**: without room, every new line of the newest message pushes the whole conversation up, in the very seconds in which he reads it.
- **Alternatives**: no room (the old movement); 60 points (fewer pushes, but one message less in view); the newest message at the top of the conversation (the order of a chat is lost).

### D9. Only his hand leaves the newest words

- **Decision**: the page keeps the newest words in view by itself and switches the anchoring of the browser off.
  Only a wheel, a touch, a key or the pointer within the last 1.5 seconds can make it stop following.
  After that the text stands still, and one button says whether there are new words and brings him back.
- **Why**: with the anchoring of the browser, removing old messages at the top sometimes counted as his scrolling, and the screen stopped following without a reason.
- **Alternatives**: to follow always (he cannot read back); to follow again after some seconds (the text jumps away while he reads).

### D10. States in words, controls quiet

- **Decision**: the top row is one line of 28 points with the state, the time, the sound of both sides and two buttons without text where the room is small.
  A paused call colours the whole row and makes "Nghe tiếp" the strongest control.
  Lost sound, late words and a model that cannot be reached are a banner in the colour of warnings; with lost sound the sign of the state changes colour too, and words that were heard by the microphone have a broken outline.
  In the wide layout the banner has reserved room above the words to say.
- **Why**: the controls are needed twice in a call, the states must not be missed, and neither may take room from the conversation.
- **Alternatives**: the old row of large buttons (60 points of the height for things that are pressed twice).

### D11. The page and two fields, nothing native

- **Decision**: the change is in the page, plus two fields in what the brain tells it: when the words of a line began, and whether a meaning is settled.
  The native app is not touched.
- **Why**: the app is signed for one Mac, and a new build can lose its permissions.
  The page works without the two fields, with the order of arrival.
- **Alternatives**: a larger default window (needs a new build, and takes room from the call).

### D12. An invented call inside the page

- **Decision**: `demo.js` plays an invented call of about 5 minutes through the same function that receives the events of the app, with their timing.
  It is loaded only when the page is opened with `?demo`; `&speed=4` plays faster and `&at=95` begins at that second.
- **Why**: the screen can be judged only while it moves, and a real call cannot be repeated or shown to others.
  The same call gives the pictures before and after, and the numbers above.
- **Alternatives**: a recorded call (private); a test that runs a browser in continuous integration (a new dependency for a page of a few hundred lines; see "Later").

## What readers without explanation found

A reader who knew nothing about the screen got ten single pictures and three questions: what did the client just say, what should I say now, and where did you look first.
The words to say were found at once in every picture, and so was the newest message of the client.
Four findings were changed, and three were kept as they are.
A second reader, with pictures of the changed screen, then named the moments with nothing new to say correctly in all five pictures that showed one.

| Finding | Answer |
| --- | --- |
| Words that were over still looked like the words to say now. | D7: a much weaker colour, and the title "Chưa có câu mới". |
| The mark of a late answer stayed coloured for the rest of the call. | D6: it is calm again with the next words to say. |
| The user's own typed sentence looked like an answer to a question. | It has the colour of his side. |
| With lost sound, the doubt about who spoke was easy to miss, and the dark appearance gave both sides nearly one colour. | D10: the sign of the state, the outline of the message, and "Qua micro" instead of "Khách" before the quoted words; a stronger tint for his side and an edge around the dark place. |
| Nothing says that the client is still speaking when a suggestion is there. | Kept: the unsettled words are lighter and the sound of her side moves; when a suggestion comes is not part of this change. |
| The reason of a warning is far from its title. | Kept: it arrives late, and a line above the words would push them (D5). |
| The quoted words of the client begin in the middle. | Kept: the end of her words is what the answer is for, and the whole message stands just above. |

## What a run of the app found

The invented call was spoken by voices of macOS into two sound files and played through the app that was built from this change: its recognition, its models, and the page in its own web view.
Nothing was played aloud, and the window was kept out of sight.
The words to say stood still in all 1077 looks of the first run, as in the replay.
Two things were wrong, and neither showed in the replay:

| Finding | Answer |
| --- | --- |
| Up to 4 messages of the client showed their English at once, in 325 of 1078 looks more than one, so a long explanation had as few as 3 whole messages in view. The style rule asked for "a later message of the client", and the web view of the app did not always notice one. | The page marks the newest message of the client itself. |
| 4 of 49 sentences of the client stayed lighter for the rest of the call, and their meaning was missing in the saved text. The recognition closed them with only a mark more, so nothing new was asked and the end was never told. | The end of such a sentence is told, with a unit test. |

A second run, after both answers, had neither: one message showed its English at a time, and all 48 sentences of the client were settled.
In its 1063 looks over 266 seconds the words to say never moved and never changed size.
The Vietnamese of the conversation had moved in 13.8 looks per minute, by 654 points per minute.
The events of that run, put through the page again, have 6 whole messages in view in the middle case and never fewer than 4.
The Vietnamese under one of its 26 suggestions was cut by the block for about a second, with the English whole.

## Risks

- At 340 by 300 points, the smallest window, the conversation has room for the newest lines only, and for none while a banner is shown.
  The words to say stay in view; the window is meant to be larger.
- About 4 in 100 suggestions of the recorded stream are longer than the block at the default size.
  They scroll inside the block, and the soft edge shows that there is more.
- In a large window the room above the words to say stays empty.
  The words keep their place beside the newest message, which is worth more than filled room.
- The page is not run by the automated checks.
  The invented call and the section "Call screen" of `docs/acceptance.md` are the proof, together with the pictures in the pull request.

## Later, if needed

| Option | Trigger |
| --- | --- |
| A check that plays the invented call in a browser in continuous integration | A change breaks the screen without anybody noticing. |
| A sign that the client is still speaking | He begins to speak too early more than once in a call. |
| A larger default window | He resizes the window in most calls. |
| Names for several clients | Calls with more than one client in which the side alone is not enough. |
