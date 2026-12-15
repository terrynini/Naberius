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

[Install](#install) · [Settings](#choose-how-naberius-reviews-your-writing) ·
[History](#read-your-history) · [Progress](#progress-and-practice) · [Voice](#portable-voice-cue) ·
[Why “Master”?](#why-naberius-calls-you-master)

## Animated desktop notifications

Naberius needs two cranes to explain a verb. To praise a single word,
he calls in all nineteen legions.

![Naberius explains “One crane takes off. Two cranes take off.” Then he praises “push” and imagines nineteen legions leaning into it.](docs/naberius-notifications.gif)

[Hear all four tips (MP4, 31 seconds)](docs/naberius-notifications.mp4?raw=true) ·
[The chair and the locked door (GIF)](docs/naberius-chair-and-door.gif)

The amber **Correction** opens with a slow “Careful.” The green **Praise**
waits on **NEXT**, then switches to **PLAY** with a quick “Bravo!” Both
cranes blink. Only the speaker moves its beak and lights up the meter.

<details>
<summary>Notification timing, controls and other alerts</summary>

Tips play in arrival order. The first popup appears when the audio is ready.
If there’s room, you can read the next tip while the current one plays.
Each stays visible for at least ten seconds from the start of playback.
The demos hold both a little longer. If audio fails, **MUTE** appears and
the text stays readable.

Click a speaking tip to stop it. Clicking a waiting tip skips only that tip.
**Mute** (`Ctrl+M`) silences automatic speech for this viewer session.
Popups still appear, and **Speak** and **Test cue** still work.

**No tip** appears when a review has no usable feedback. Naberius speaks
a fallback line without adding it to the saved review or the suggested wording.

![Blue No tip notification with the message “No tip came through, Master. I sent one knock down the line. Two came back.”](docs/naberius-no-tip.png)

**Test cue** plays a greeting from the viewer without creating a history
entry. Use **Dismiss** or **×** to close it.

![Purple Test cue notification with the spoken greeting, audio meter and Dismiss button](docs/naberius-test-cue.png)

</details>

## Requirements

- Windows 10 or 11 for the installer and automatic hook.
- Local Codex with a signed-in CLI or an OpenAI API key.
- Python 3.10 or later with `tkinter` and `sqlite3`. No `pip` packages are needed.

## Install

Naberius sends a copy of each prompt to a second model and saves the
original and review on your PC. Spoken tips can quote your writing.
See [Privacy and storage](SECURITY.md).

1. Open PowerShell in the repository folder and run the installer.

   ```powershell
   powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
   ```

2. In **Codex > Settings > Hooks**, review and trust the Naberius `UserPromptSubmit` hook.
3. Open **Naberius** from the desktop shortcut. If you need to add an API key,
   use **Settings** before sending your first prompt.
4. Try `She have my chair.` in Codex. Look for `She has my chair.` in the
   viewer and listen for what Naberius thinks of the arrangement.

Add `-NoDesktopShortcut` to skip the shortcut. To upgrade, close the viewer,
run the installer again and reopen Naberius. It upgrades your history in place.
While updating the hook, the installer keeps commands from other projects,
even if their script has the same name. It backs up `hooks.json` before changing it.

## Choose how Naberius reviews your writing

Open **Settings** (`Ctrl+,`) and choose a review mode.

| Mode | How Naberius chooses a key |
| --- | --- |
| Automatic | Checks `OPENAI_API_KEY`, then `CODEX_API_KEY`, then the saved key. This is the default. |
| Saved key | Uses the key saved in Naberius and ignores environment keys for direct requests. |
| CLI only | Skips direct API requests and keeps any saved key for later. |

If there’s no matching key or the API request fails, Naberius uses the Codex CLI.

To add or replace a key, paste it into **OpenAI API key**. Leave it blank to
keep the saved key. **API model** applies only to direct requests.
**Use default** restores the original model ID.

**Save changes** checks the format locally and applies your settings to the
next prompt. **Back to history** or `Esc` discards unsaved changes.

![Naberius settings with a saved key and review mode controls](docs/naberius-settings.png)

**Remove key…** deletes the saved copy after confirmation. It leaves environment
variables and your OpenAI account unchanged. The viewer and the optional
`src\set_naberius_key.ps1` script use the same Windows DPAPI storage.

<details>
<summary>How Naberius checks a review</summary>

The hook sends the full prompt as a JSON field named `writing`. It makes at
most one direct API call per submission, with `store: false` and an output
budget of up to 8,192 tokens.

Naberius reviews each distinct message, including follow-ups sent while
Codex is working. If the same session and turn deliver exactly the same
text twice, only one review proceeds. Repeating a sentence in a new turn
still earns a fresh review.

The model returns edits, one category and a tip in a single response.
Each edit must match exactly once, and edits cannot overlap.
Naberius applies them to a copy. A verified change
earns a correction and an empty edit list earns praise. The suggested
wording keeps your voice. Naberius saves his jokes for the spoken tip
and avoids em dashes.

Local checks catch incomplete replies, ambiguous edits and some contradictions,
such as a tip asking for a comma when the suggestion has none. Naberius can
retry once through the CLI with the original and the reason for the failed
check. If both attempts fail, history and the latest result stay intact.
Open **History > Activity** to see what happened.

</details>

[Review workflow](docs/workflow.md) · [Offline walkthrough](docs/naberius-workflow.html)

## Read your history

Select a row in **Naberius** to see the tip above your original and the
suggested wording. Removed words appear in red. Additions have a green underline.
The **ID** stays with the review even when other rows are deleted. If you’re
reading an older review, an incoming tip leaves it selected.

**Category** shows each correction’s current label, including your changes.
Older corrections without a label show **Uncategorized**. Praise and **No tip**
leave the column blank. In narrow windows, the selected row’s local time and
review mode move below the reading panes.

![Naberius History showing categories and a sample correction side by side with the original](docs/naberius-viewer.png)

| Action | Controls |
| --- | --- |
| Find writing | **Find…** (`Ctrl+F`) searches the full history by text or ID, such as `#57`. Add a feedback type, category or date range. Use **Clear** to return to all rows. |
| Review the tutor | Select one result and open **Rate tip**, or right-click its row. Choose **Helpful**, **Disputed** or **Unrated**. |
| Change a label | In the same menu, choose **Change category**. Select **Original** to restore the model’s label. |
| Copy text | **Copy original** preserves line breaks. **Copy suggestion** copies the rewrite. |
| Replay a tip | Select **Speak correction**, **Speak praise** or **Speak message**. |
| Resize the list | Drag the handle below it. Double-click to reset. With the handle focused, use `↑`, `↓` and `Enter`. |
| Resize the reading panes | Drag the divider between the two texts. |
| Resize text | Use **A−** and **A+** or `Ctrl+-` and `Ctrl++`. Reset with `Ctrl+0`. |

Use the page arrows to browse 500 results at a time. Press `F5` to refresh.
Layout, mute and text size reset when you close the viewer. Your ratings and
category changes stay in SQLite alongside the original model response.

<details>
<summary>How the viewer handles older reviews</summary>

If an older suggestion contains only a quotation, the viewer can restore
the surrounding text when displaying or copying it. It can also recover
missing tip labels from “Careful.” or “Bravo!” and explain simple edits
when a tip only says to compare highlights. Replay uses the same explanation
you see. These adjustments leave the database and Markdown files unchanged.

</details>

### Statistics

Open **Statistics** for totals across the full history. **Correct rate** is
the number of praised prompts divided by the number praised or corrected.
**No tip** and **Disputed** count toward prompt activity and stay out of the
rate and category chart. **N/A** means there are no graded prompts.

Switch the calendar between **Prompt count** and **Correct rate**. Dates
use your computer’s local time. Hover over a day for a breakdown. Click
a populated day to open its reviews. Use the arrow keys to move by day
or week, `Enter` to open the selection and `Home` to return to today.

Select **Categories** to see the main fix in each corrected prompt for
the selected month or **All time**. The four categories are **Grammar**,
**Spelling**, **Punctuation & Capitalization**, and **Word Choice**.
Percentages use only labeled corrections. Click a bar to see the reviews
behind its count. Use ↑ or ↓ to choose a bar and `Enter` to open it.
Naberius should leave style preferences alone.

<details>
<summary>See the monthly heatmap with sample data</summary>

![Statistics tab showing all-time totals and daily prompt counts for August](docs/naberius-statistics.png)

</details>

### Progress and practice

**Progress** compares the last 7 or 30 local calendar days, including today,
with the preceding period of the same length. It shows the change in correct
rate in percentage points, prompt counts and days with at least one review.

Choose **Top category** to revisit the most frequent kind of correction.
**Common changes** groups short word or phrase replacements, such as
`fly → flies`. Select a change to see the examples.

**Practice** asks which of two versions matches the saved correction.
Press `1` or `2` to answer and read the saved tip. You can open that row
to dispute it. The quiz draws up to five distinct examples from the same
sample of 200 recent short corrections. It skips disputed entries, makes
no model request and leaves your statistics unchanged.

<details>
<summary>See Progress with sample data</summary>

![Progress comparing two weeks and linking common edits to their original reviews](docs/naberius-progress.png)

</details>

### Delete one or more results

1. Select a row. Use **Ctrl-click** (**Command-click** on macOS) to toggle
   individual rows or **Shift-click** to select a range. With the list focused,
   `Ctrl+A` selects the current page of results, up to 500 rows.
2. Check the count on the bottom-left delete button. Click it or press
   `Delete` with the list focused. New arrivals stay out of your selection.
3. Review the selection and choose **Yes** to confirm. The default is **No**.

**Deletion is permanent.** Naberius removes the selected rows and their
Markdown files. If you delete the latest result, `latest.md` updates to
the newest remaining review.

### Inspect a review

**Activity** shows up to 20 submissions from the last 24 hours, including
failed attempts and missed alerts. Open a saved row to replay its tip.
If no review was saved, submit the prompt again in Codex to retry.
The latest failure summary remains in `error.txt` after a later success.

Diagnostics are off by default. To investigate an unexpected correction,
enable **Keep latest diagnostic report** in **Settings**, then **Save changes**.
After your next prompt, select **View report**. The report shows the route,
model reply and validation decision for each attempt. It may quote private writing.

Only the latest report is kept. Disable the option and save to remove it.
Deleting the associated history row also removes the report. After 24 hours
Naberius removes it the next time the viewer starts or you open the report.

### Local files

Naberius stores these files in `%USERPROFILE%\.codex\naberius`, outside
the repository. Keep this folder private.

| File | Content |
| --- | --- |
| `history.sqlite3` | Original writing, reviews, dates, ratings, category changes and delivery status |
| `results\` | One Markdown file for each result |
| `latest.md` | A copy of the latest result |
| `api_key.dpapi` | API key encrypted for your Windows account |
| `settings.json` | Review mode, API model ID and diagnostic preference |
| `diagnostics.json` | Optional report for the latest review |
| `error.txt` | Time, stage and brief reason for the most recent hook failure |
| `cue.wav` | A local recording of the notification voice |

## Portable voice cue

To use the same greeting on another Windows PC, install Naberius there
and copy only `cue.wav` into its [local folder](#local-files). Updates
preserve the recording. If yours still says “Summoner,” move it to a
backup folder and rerun the installer to record a new greeting.

For live tips, Naberius uses the computer’s own speech engine. Leave the
viewer open or minimized on Windows for faster playback. It silently prepares
the voice and audio device, then reuses both until you close it. Reopen the
viewer after changing your Windows voice.

<details>
<summary>Voice playback and animation timing</summary>

Run `python voice.py` in the app folder to play the greeting. For new reviews,
the hook signals the viewer as soon as it saves a result. On a notification
launch, the viewer picks up pending reviews saved in the past five minutes,
in order. Opening History yourself leaves old reviews silent. The viewer also
checks periodically for new rows. It sends the tip to a hidden PowerShell
process through standard input and keeps the audio in memory.

On Windows, the viewer measures volume in 20-millisecond intervals for
spoken tips and 16-bit PCM cues. The beak and meter follow the
[audio device’s playback position](https://learn.microsoft.com/en-us/windows/win32/api/mmeapi/nf-mmeapi-waveoutgetposition)
and catch up after a slow frame. If the device cannot report its position,
the viewer uses elapsed time.

</details>

<details>
<summary>Play the cue or open the viewer on macOS and Linux</summary>

Put `src/voice.py` and `cue.wav` in the same folder and run `python3 voice.py`.
macOS uses `afplay`. Linux uses `paplay`, `pw-play`, `aplay` or `ffplay`.
Without the recording, the player uses `say` on macOS or `espeak-ng` or
`espeak` on Linux. Live animation timing follows the words, punctuation
and speaking rate.

For the viewer, put `viewer.pyw`, `naberius_alert.py`, `naberius_store.py`,
`naberius_history.py`, `naberius_panels.py`, `naberius.png`, `voice.py` and
your `history.sqlite3` in a private folder. Close the app before copying history.
Run `python3 viewer.pyw` with Tkinter installed.

</details>

## Why Naberius calls you Master

Entry 24 gives Naberius no dialogue. We chose **Master** from two other
passages in *The Goetia*.

- [The Magical Circle](https://en.wikisource.org/wiki/The_Lesser_Key_of_Solomon#The_Magical_Circle)
  places the word “Master” in the red square at the center of the circle.
- [The Address Unto the Spirit Upon His Coming](https://en.wikisource.org/wiki/The_Lesser_Key_of_Solomon#The_Address_Unto_The_Spirit_Upon_His_Coming)
  has the human speaker identify himself to the spirit as “thy master.”
  The same passage calls the person performing the ritual the “exorcist.”

You command Naberius. He still gets to correct your grammar. His dry wit,
the voices in the static, the silver coronet and the crimson mantle are
our additions. Channel 24 comes from his entry number. The nineteen silver
marks around him represent his legions. The portrait, lettering and waveform
are original artwork drawn with Tkinter in
[`naberius_alert.py`](src/naberius_alert.py).

Read the [full text on Wikisource](https://en.wikisource.org/wiki/The_Lesser_Key_of_Solomon),
browse the [original 1904 scans](https://commons.wikimedia.org/wiki/File:The_Book_of_the_Goetia_%28Mathers-Crowley,_1904%29.djvu)
or see the [1916 edition on Project Gutenberg](https://www.gutenberg.org/ebooks/72679).

## Test

Run `py -3 -m unittest discover -s tests -v` from the repository root.

## Remove the hook

Run this from the repository folder in PowerShell.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -RemoveHook
```

This stops automatic reviews. It leaves the viewer, shortcut, key and
history in place.
