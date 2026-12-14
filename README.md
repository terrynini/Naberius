<img src="src/naberius.png" alt="Naberius, a crowned black crane" width="80" height="80">

# Naberius

Naberius is a writing tutor for local Codex. Send a prompt and a crowned black
crane reads you a short tip in a separate desktop notification. Your original
prompt goes to Codex unchanged.

> (24.) NABERIUS.—The Twenty-fourth Spirit is Naberius. He is a most
> valiant Marquis, and showeth in the form of a Black Crane fluttering about
> the Circle, and when he speaketh it is with a hoarse voice. He maketh
> men cunning in all Arts and Sciences, but especially in the Art of Rhetoric.
> He restoreth lost Dignities and Honours. He governeth 19 Legions of
> Spirits. His Seal is this, which is to be worn, etc.
>
> [*The Book of the Goetia of Solomon the King*, entry 24, “Naberius” (1904, p. 18)](https://aleistercrowleytimeline.com/Publications/Crowley/Books/Goetia/Goetia-Scan.pdf#page=32)

## Animated desktop notifications

Naberius needs two cranes to explain a verb. To praise a single word,
he calls in all nineteen legions.

![Naberius explains “One crane takes off. Two cranes take off.” Then he praises “push” and imagines nineteen legions leaning into it.](docs/naberius-notifications.gif)

The amber **Correction** speaks first. Watch the green **Praise** above it
switch from **NEXT** to **PLAY**. Both cranes blink. Only the speaker moves
its beak and lights up the meter.

[Hear all four tips in Naberius’s voice (MP4, 31 seconds)](docs/naberius-notifications.mp4?raw=true)
or select **Test cue** in the viewer for a greeting. The demos keep both
notifications visible a little longer so you can read along.

<details>
<summary>See the No tip and Test cue notifications</summary>

**No tip** appears when a saved review has no usable feedback. Naberius
speaks a fallback line and leaves the saved review unchanged.

![Blue No tip notification with the message “No tip came through, Master. I sent one knock down the line. Two came back.”](docs/naberius-no-tip.png)

**Test cue** plays a greeting without adding a history entry. This is the
only popup with a **Dismiss** button.

![Purple Test cue notification with the spoken greeting, audio meter and Dismiss button](docs/naberius-test-cue.png)

</details>

[Install Naberius](#install) · [Read your history](#read-your-history) ·
[Review workflow](docs/workflow.md) · [Offline walkthrough](docs/naberius-workflow.html)

## Requirements

- Windows 10 or 11.
- Local Codex with a signed-in CLI, or an OpenAI API key.
- Python 3.10 or later with `tkinter` and `sqlite3`.

Naberius uses the Python standard library. It needs no `pip` packages.

## Install

1. Open PowerShell in this repository.
2. Run `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\install.ps1`.
3. Open **Codex > Settings > Hooks**.
4. Review and trust the Naberius `UserPromptSubmit` hook.

If you do not want a Desktop shortcut, add `-NoDesktopShortcut` to the install command.
Run the installer again after you update the repository.

## Choose how Naberius reviews your writing

1. Open **Naberius** on Windows and select **Settings** or press `Ctrl+,`.
2. Choose a review mode. To add or replace a key, paste it into **OpenAI API key**.
   Leave this field blank to keep the current key.
3. Optionally change **API model**. **Use default** restores the original model ID.
   This field affects direct API requests only.
4. Select **Save changes**. The next prompt uses the new settings.
   **Back to history** or `Esc` closes the page and discards unsaved edits.

![Naberius settings with a saved key and review mode controls](docs/naberius-settings.png)

| Mode | How Naberius chooses a key |
| --- | --- |
| Automatic | Checks `OPENAI_API_KEY`, then `CODEX_API_KEY`, then the saved key. This is the default. |
| Saved key | Uses the key saved in Naberius and ignores environment keys for direct requests. |
| CLI only | Skips direct API requests and keeps any saved key for later. |

Naberius uses the Codex CLI when no matching key is available or the API request fails.
Saving checks the input format locally. It makes no test request. Check the **Mode**
column in history to see how a review ran.
Both routes put the complete message in a JSON field called `writing`.
The model returns a list of edits and one spoken tip. Naberius checks that
each edit matches exactly once in the original and that no edits overlap.
It applies the accepted changes to a copy, preserving everything outside those phrases.
The API output budget grows with the submitted text, up to 8,192 tokens.
If an edit is ambiguous, a reply is incomplete, or a tip is missing, the hook
can retry once through the CLI with the original message. It also checks for
replies that drop the request around a quotation. It makes at most one direct
API call per submission.
If neither attempt yields a usable review, the hook writes a local error to
`%USERPROFILE%\.codex\naberius\error.txt` and leaves the history and latest result intact.

**Remove key…** asks for confirmation, then deletes the local copy immediately.
Environment keys and the key in your OpenAI account stay unchanged.
The viewer and the optional `src\set_naberius_key.ps1` script share the same
Windows DPAPI storage. Keep keys out of chat and the repository.

## Inspect a review

Diagnostics are off by default. To investigate an unexpected correction,
enable **Keep latest diagnostic report** in **Settings**, then **Save changes**.
After your next prompt, select **View report**. The report shows the route,
model reply and validation decision for each attempt. It may quote private writing.

Only the latest report is kept. Disable the option and save to remove it.
Deleting the associated history row also removes the report. After 24 hours
Naberius removes it the next time the viewer starts or you open the report.

## Use Naberius

Send a prompt in a local Codex chat.
Naberius writes feedback without changing the Codex answer.
It opens a small alert and adds the result to its viewer.
Naberius calls you [Master](#why-naberius-calls-you-master). He explains one
change in plain English or points out what makes your words work. The suggested
wording stays in your own voice. His personality comes through in the spoken tip.

Try sending `She have my chair.` Naberius might suggest `She has my chair.`
and take the loss personally.

![Naberius teaches “has” with “I have nineteen legions. She has my chair.” Then he praises the eerie calm of “test sentence” and circles a locked door.](docs/naberius-chair-and-door.gif)

### How notifications work

The first popup appears when playback starts. If another tip arrives while
Naberius speaks, you can read it early in the **NEXT** popup. If the screen
is full, the next tip waits for space. Alerts speak in order and stay visible
for at least ten seconds from playback start, longer if needed. If audio
fails, the message remains readable with a **MUTE** label.

Praise opens with a quick “Bravo!” and corrections with a slower “Careful.”
The rest plays at the usual speed.
Naberius adds the opening locally. An empty edit list earns praise. A verified
change gets a correction, followed by the model’s explanation.
Older entries get the same labels and spoken openings when you replay them.
When a saved tip only told you to compare highlights, Naberius can explain
recognizable edits such as shortening “the door of the car” to “the car door.”
The viewer and voice use the same explanation. This leaves the archive intact.
If an older response is missing its tip label, Naberius can recover a clearly marked
“Bravo!” or “Careful.” line. When there is no usable tip, the **NO TIP** card
and popup show the same short message Naberius speaks. Select **Speak message**
to replay it. The message stays out of the saved feedback and the copyable rewrite.
Select **Speak praise** or **Speak correction** to replay the selected alert.

Click anywhere on a **Praise**, **Correction**, or **No tip** popup to dismiss it.
The test cue has **Dismiss** and **×** buttons. Dismissing a queued tip
before its turn skips its speech.

The popup looks like an old horror broadcast. A scan line rolls across the
crane while the tape counter ticks. On Windows, the beak and meter follow
the [playback position](#portable-voice-cue) of the spoken tip.
The portrait, lettering and waveform are original artwork drawn in
[`naberius_alert.py`](src/naberius_alert.py) with Tkinter.
Naberius avoids em dashes in its feedback.

## Why Naberius calls you Master

In [entry 24 of *The Goetia* (1904, p. 18)](https://aleistercrowleytimeline.com/Publications/Crowley/Books/Goetia/Goetia-Scan.pdf#page=32),
Naberius is a marquis who appears as a black crane with a hoarse voice.
He commands nineteen legions, teaches rhetoric and restores lost honors.
The entry gives him no dialogue. We chose **Master** for his voice in the app
based on two other passages.

- [The Magical Circle](https://en.wikisource.org/wiki/The_Lesser_Key_of_Solomon#The_Magical_Circle)
  places the word “Master” in the red square at the center of the circle.
- [The Address Unto the Spirit Upon His Coming](https://en.wikisource.org/wiki/The_Lesser_Key_of_Solomon#The_Address_Unto_The_Spirit_Upon_His_Coming)
  has the human speaker identify himself to the spirit as “thy master.”
  The same passage calls the person performing the ritual the “exorcist.”

That relationship gives the tutor his sense of humor. You command Naberius.
He still gets to correct your grammar. His pride, dry wit and occasional remarks
about voices in the static are our additions. So are the silver coronet and
crimson mantle in his portrait. Channel 24 comes from his entry number, and
the nineteen silver marks around him represent his legions.

Read the [full text on Wikisource](https://en.wikisource.org/wiki/The_Lesser_Key_of_Solomon),
browse the [original 1904 scans](https://commons.wikimedia.org/wiki/File:The_Book_of_the_Goetia_%28Mathers-Crowley,_1904%29.djvu)
or see the [1916 edition on Project Gutenberg](https://www.gutenberg.org/ebooks/72679).

## Read your history

Open **Naberius** from the Desktop shortcut with the crowned crane icon.
The viewer keeps the channel 24 artwork still and uses warm text on charcoal.
Select a row to see the tip above the original and suggested wording.
Removed words appear in soft red and additions are underlined in green.

![Naberius showing a correction with sample writing side by side](docs/naberius-viewer.png)

Use the **ID** column to refer to an entry by its permanent number, such as **#42**.
IDs stay the same after refreshes and deletions.
For older suggestions that match just a quotation, the viewer can restore the
surrounding words from the original when displaying and copying the suggestion.
The stored original, suggestion, and Markdown file stay unchanged.
Drag the handle below the list up or down to show fewer or more rows.
Double-click it to restore automatic sizing. You can also press `Tab` to
focus the handle, use `↑` or `↓` to change the height, and press `Enter` to reset.
Drag the divider between the two texts to give either version more room.

Use **A−** and **A+** or `Ctrl+-` and `Ctrl++` to resize the text in the list,
tip, and both reading panes. Press `Ctrl+0` to restore the default text size.
These settings last until you close the viewer.
Select **Copy original** to copy the full submitted text,
including line breaks, or **Copy suggestion** to copy the rewrite.

Naberius stores its files in `%USERPROFILE%\.codex\naberius`:

| File | Content |
| --- | --- |
| `history.sqlite3` | All original prompts, suggestions, tips, and times |
| `results\` | One Markdown file for each result |
| `latest.md` | A copy of the latest result |
| `api_key.dpapi` | API key encrypted for your Windows account |
| `settings.json` | Review mode, API model ID and diagnostic preference |
| `diagnostics.json` | Optional report for the latest review |
| `cue.wav` | A local recording of the notification voice |

The installer keeps private data outside the repository.
The API request uses `store: false`.

## Portable voice cue

On Windows, the installer creates `cue.wav` from your local system voice.
Select **Test cue** or run `python voice.py` to play it. To bring the same cue to
another PC, copy **only**
`%USERPROFILE%\.codex\naberius\cue.wav` into that PC's Naberius app folder after
installing. The installer does not overwrite an existing cue. The WAV file is
ignored by Git and stays on your computer unless you choose to copy it.
If an older **Test cue** still says “Summoner,” move `cue.wav` to a backup
folder and run the installer again to record the new greeting. Previously
saved tips keep their original wording.

The voice player also runs on macOS and Linux. Copy `src/voice.py` and your
`cue.wav` into the same folder, then run `python3 voice.py`. macOS uses `afplay`;
Linux uses an available `paplay`, `pw-play`, `aplay`, or `ffplay`. Without a WAV file,
the player uses the local system voice (`say` on macOS or `espeak-ng`/`espeak` on
Linux). This may sound different. For the history viewer, put `viewer.pyw`,
`naberius_alert.py`, `naberius_store.py`, `naberius.png`, `voice.py`, and your `history.sqlite3`
together in a private folder and run `python3 viewer.pyw`. Python needs Tkinter. The automatic Codex hook
and installer currently require Windows.

Spoken feedback uses the system voice installed on that computer. Naberius
compares the original and suggested wording locally. It passes the reviewed
feedback to the speech engine through standard input. A tip that quotes your
writing will speak that quote too.

For faster speech on Windows, leave the viewer open or minimized. It starts
one hidden PowerShell process and opens the audio device in the background.
The first alert may still need to wait for setup. Later tips reuse the same
speech engine and audio device. Warm-up is silent, and closing the viewer
releases both. If you change the Windows voice, reopen the viewer to use it.

When a review is saved, the hook's notification launch signals the open
viewer to check for new rows without bringing it to the foreground. The
regular history check still runs as a fallback. Speech preparation is local
and begins after the model returns the review.

On Windows, the viewer measures the volume of spoken tips and 16-bit PCM
test cues in 20-millisecond intervals. The bill and level meter follow the
[audio device’s playback position](https://learn.microsoft.com/en-us/windows/win32/api/mmeapi/nf-mmeapi-waveoutgetposition).
After a slow screen update they jump to the current sound. If the device
cannot report its position, the viewer estimates it from elapsed time.
The tip audio stays in memory.
For live speech on macOS and Linux it estimates the timing from the words,
punctuation and speaking rate.

## Delete one or more results

1. Click a row in the history list. **Ctrl-click** to add or remove individual
   rows, or **Shift-click** the last row to select a range. On macOS use
   **Command-click** to toggle a row.
2. Check the count on the delete button at the bottom left. Click the button
   or press **Delete** while the list has focus.
3. Review the selection and choose **Yes** to confirm. The dialog defaults to **No**.

With the list focused, **Ctrl+A** selects all loaded results, up to the 500 most recent.
New results that arrive during a batch selection stay out of that selection.
Naberius removes the selected original texts and feedback from SQLite and
deletes their saved Markdown files.
If you delete the latest result, `latest.md` changes to the newest remaining result.
This action has no undo function.

## Test

Run `py -3 -m unittest discover -s tests -v` from the repository root.

## Remove the hook

Open `%USERPROFILE%\.codex\hooks.json`.
Remove the Naberius command from `UserPromptSubmit`.
The history and key stay in `%USERPROFILE%\.codex\naberius` until you remove them.
