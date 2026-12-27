# Permissions on macOS

Live sessions capture audio on the Mac, and macOS asks for permission before an application can do that.
This page lists the permissions, explains which application they belong to, and shows where to grant them.

## The live app

These permissions belong to the app "Trợ lý cuộc gọi", which `li app` installs.

| Permission | Needed for | Settings location |
| --- | --- | --- |
| Screen & System Audio Recording | Hearing the client: the sound that the Mac plays | System Settings > Privacy & Security > Screen & System Audio Recording |
| Microphone | Hearing you | System Settings > Privacy & Security > Microphone |

macOS asks for both when you press "Bắt đầu nghe" for the first time.
It has one common permission for the screen and the system audio; the app uses only the audio and never looks at the screen.
Without a permission, the app shows a banner with the button "Mở cài đặt", which opens the right settings.
After switching the permission on, close the app and open it again.
An update of the project keeps the permissions as long as the app itself is not built again.

To see the prompts again, close the app and run:

```bash
tccutil reset ScreenCapture com.github.huy-hieuu.live-interpreter
tccutil reset Microphone com.github.huy-hieuu.live-interpreter
```

The rest of this page is about `li start`, the captions in the terminal.

## Which permissions the terminal needs

| Permission | Needed for | Settings location |
| --- | --- | --- |
| System Audio Recording | Capturing all system audio or one application (`--source app:<name>`) | System Settings > Privacy & Security > Screen & System Audio Recording, under System Audio Recording Only |
| Microphone | Capturing your own voice with `--mic` (off by default) | System Settings > Privacy & Security > Microphone |

`li start` never asks for screen recording.
Its system audio capture uses a Core Audio process tap, which needs System Audio Recording only.
The microphone is opened only when you switch it on; with it off, macOS never asks for it.

## Why the terminal application is named

`li` runs inside a terminal, and it starts the small capture helper `audiotap` as a child process.
macOS gives permissions to the application that the user started, so the permission belongs to the terminal: Terminal, iTerm, Visual Studio Code or whichever application runs `li`.
Error messages and `li doctor` name that application, taken from the `TERM_PROGRAM` environment variable.
If you run `li` from another terminal later, macOS asks again for that terminal.

## Granting the permissions

1. Build the capture helper once: `native/audiotap/build.sh`.
2. Run `uv run li doctor`.
   It shows the state of System Audio Recording, and of Microphone when `capture.mic` is on.
3. Start a live session: `uv run li start`.
   The first start asks for System Audio Recording.
   Choose Allow.
4. If you chose Don't Allow before, open System Settings > Privacy & Security > Screen & System Audio Recording.
   Under System Audio Recording Only, switch on your terminal application.
   Use the + button to add it when it is not listed.
5. For the microphone, run `uv run li start --mic` once and allow the request, or switch on the terminal application in System Settings > Privacy & Security > Microphone.
6. Quit and reopen the terminal application after changing a setting, then start `li` again.

When the system audio permission is missing, `li start` stops with a message that names the setting and does not report a live session.
When only the microphone permission is missing, the captions work, and a message says that the microphone gives no signal.

## Silence warning

If a session receives only digital silence for 30 seconds, `li` warns once and keeps running.
Usually nothing is playing yet.
If something is playing, the permission is probably missing: macOS delivers silence instead of an error in some cases.
Check the setting above.

## Starting over

To see the first-run prompts of `li start` again, reset the permissions of your terminal application, then quit and reopen it:

```bash
tccutil reset AudioCapture <bundle identifier of the terminal>
tccutil reset Microphone <bundle identifier of the terminal>
```

For example, Terminal is `com.apple.Terminal` and iTerm is `com.googlecode.iterm2`.
Then follow the steps under [Granting the permissions](#granting-the-permissions).
