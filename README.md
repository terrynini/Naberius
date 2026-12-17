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

[Try the demo](#try-the-demo) · [Install](#install) · [Settings](#choose-how-naberius-reviews-your-writing) ·
[History](#read-your-history) · [Statistics](#statistics) · [Progress and practice](#progress-and-practice) ·
[Activity](#activity-and-diagnostics) · [Voice](#portable-voice-cue) · [Why “Master”?](#why-naberius-calls-you-master)

## Animated desktop notifications

Naberius needs two cranes to explain a verb. To praise a single word,
he calls in all nineteen legions.

![Naberius explains “One crane takes off. Two cranes take off.” Then he praises “push” and imagines nineteen legions leaning into it.](docs/naberius-notifications.gif)

[Hear all four tips (MP4, 31 seconds)](docs/naberius-notifications.mp4?raw=true) ·
[The chair and the locked door (GIF)](docs/naberius-chair-and-door.gif)

The amber **Correction** opens with a slow “Careful.” The green **Praise**
waits on **NEXT**, then switches to **PLAY** with a quick “Bravo!” Both
cranes blink. Only the speaker moves its beak and lights up the meter.

### Mute or skip a tip

Tips play in arrival order. The first popup appears when the audio is ready.
If there’s room, you can read the next tip while the current one plays.
Each stays visible for at least ten seconds from the start of playback.
The demos hold both a little longer. If audio fails, **MUTE** appears and
the text stays readable.

Click a speaking tip to stop it. Clicking a waiting tip skips only that tip.
**Mute** (`Ctrl+M`) silences automatic speech for this viewer session.
Popups still appear, and **Speak** and **Test cue** still work.

### No tip and Test cue

**No tip** appears when a review has no usable feedback. Naberius speaks
a fallback line without adding it to the saved review or the suggested wording.

![Blue No tip notification with the message “No tip came through, Master. I sent one knock down the line. Two came back.”](docs/naberius-no-tip.png)

**Test cue** plays a greeting from the viewer without creating a history
entry. Use **Dismiss** or **×** to close it.

![Purple Test cue notification with the spoken greeting, audio meter and Dismiss button](docs/naberius-test-cue.png)

## Try the demo

[Watch the viewer tour](docs/naberius-viewer-tour.mp4?raw=true) (1 min 18 sec, silent MP4 with captions and 11 chapters)

To follow along, run this from the repository folder with Python 3.10 or
later, Tkinter and SQLite.

```powershell
py -3 src\demo.py
```

On macOS or Linux, use `python3 src/demo.py`. The demo opens the real viewer
with **600 fictional reviews** in a temporary folder. It runs without Codex,
an API key or an installed hook. The purple **LOCAL DEMO** strip marks the
temporary window. Close it and run the command again to start fresh.

![The demo opens on review #600. The crane carries a warning and nineteen legions carry the paperwork. The two panes highlight carry and carries.](docs/naberius-viewer.png)

1. Start on **#600** and compare `carry` with `carries`. Choose **Speak correction**
   to hear why the nineteen legions get a different verb.
2. Choose **Send two samples** to simulate two messages in one Codex turn.
   **#601** changes `One crane guard` to `One crane guards`. **#602** praises
   a door that knocks back. Each gets a History row and a notification.
3. Try **Mute** and send another pair. Both popups appear silently. Choose
   **Test cue** to hear the greeting without adding a review.

The examples below start from a fresh demo. Its dates follow your local
calendar. The screenshots use August 2026. The demo simulates API and CLI
reviews, delivery outcomes and diagnostics. Key entry is disabled.

## Requirements

Automatic reviews require Windows 10 or 11, local Codex and Python 3.10
or later with `tkinter` and `sqlite3`. Sign in to the Codex CLI or provide
an OpenAI API key. No `pip` packages are needed.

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

With the hook installed, **only a new writing review contacts a model**.
One request covers edits, the category and the spoken tip or praise. The
Codex CLI handles reviews when the selected key is unavailable or a direct
request fails. **CLI only** still sends the prompt to a model.

Search, ratings, charts, practice and voice playback run locally. Muting or
closing the viewer leaves automatic reviews enabled.

To add or replace a key, paste it into **OpenAI API key**. Leave it blank to
keep the saved key. **API model** applies only to direct requests.
**Use default** restores the original model ID.

**Save changes** checks the format locally and applies your settings to the
next prompt. The **Back** button or `Esc` discards unsaved changes.

![Windows Settings showing Automatic mode, an empty API key field and the optional diagnostic report](docs/naberius-settings.png)

**Remove key…** deletes the saved copy after confirmation. It leaves environment
variables and your OpenAI account unchanged. The viewer and the optional
`src\set_naberius_key.ps1` script use the same Windows DPAPI storage.

### How Naberius checks a review

The hook sends the full prompt as a JSON field named `writing`. It makes at
most one direct API call per submission, with `store: false` and an output
budget of up to 8,192 tokens.

Naberius reviews each distinct message, including follow-ups sent while
Codex is working. If the same session and turn deliver exactly the same
text twice, only one review proceeds. Repeating a sentence in a new turn
still earns a fresh review.

Each edit must match exactly once, and edits cannot overlap. Naberius
applies the edits to a copy. A verified change earns a correction and
an empty edit list earns praise. Naberius saves his jokes for the spoken
tip and avoids em dashes in suggestions.

Local checks catch incomplete replies, ambiguous edits and some contradictions,
such as a tip asking for a comma when the suggestion has none. Naberius can
retry once through the CLI with the original and the reason for the failed
check. If both attempts fail, history and the latest result stay intact.
Open **History > Activity** to see what happened.

[Review workflow](docs/workflow.md) · [Offline walkthrough](docs/naberius-workflow.html)

## Read your history

Each review keeps its **ID** even after other rows are deleted. Select a row
to compare your original with the suggestion. Red marks removed text and
a green underline marks additions. A new review leaves an older selection in place.

Try these examples in the demo.

| Review | What to try |
| --- | --- |
| **#600** · Grammar | Use **Copy original** and **Copy suggestion** to compare the two versions. |
| **#599** · Spelling | Compare the highlighted letters in `teh → the`. |
| **#598** · Praise | Choose **Speak praise**. Both panes keep the original sentence. |
| **#597** · Word Choice | Listen to the tip about `hear` and `here`. |
| **#596** · Punctuation & Capitalization | Look for the lowercase `t` that starts the sentence. |
| **#595** · No tip | Choose **Speak message**. Naberius reads the fallback line without adding it to the suggestion. |
| **#594** · Helpful | Open **Helpful** and choose **Unrated** to clear the existing rating. |
| **#593** · Two lines | Use **Copy original** to keep the line break after `The screen went dark.` |

**Category** shows your current label. Older corrections without one show
**Uncategorized**. Praise and **No tip** leave the column blank.

### Find a review

Open **Find…** (`Ctrl+F`) and search for `nineteen legions`. Review **#600**
matches because those words appear in the tip. Search also covers originals
and suggestions. Enter `#599` to go directly to a review on any page.

![Find in history with nineteen legions, Corrections, Grammar and a one-day date range](docs/naberius-find.png)

Combine a phrase with feedback, category or local dates in `YYYY-MM-DD`
format. Choose **Show results**, then **Filtered…** to adjust the search
or **Clear** to return to all reviews.

### Rate a tip or change its category

Select **#599**, open **Rate tip** and choose **Disputed**. You can also
right-click a row to open the same menu. Mark **#597** as **Helpful**,
then use **Change category** to switch it from **Word Choice** to
**Spelling**. History and the charts update together.

![History shows Disputed on #599, Helpful on #597 and the updated Spelling label beside the highlighted hear and here](docs/naberius-ratings.png)

To reset the example, choose **Unrated** on both rows. On **#597**, choose
**Change category > Original**. The original response stays in SQLite.

### Browse and resize History

| Action | Controls |
| --- | --- |
| Browse | Use the page arrows to browse 500 results at a time. Press `F5` to refresh. |
| Resize the list | Drag the handle below it. Double-click to reset. With the handle focused, use `↑`, `↓` and `Enter`. |
| Resize the reading panes | Drag the divider between the two texts. |
| Resize text | Use **A−** and **A+** or `Ctrl+-` and `Ctrl++`. Reset with `Ctrl+0`. |

In narrow windows, the selected row’s local time and review mode move below
the reading panes. Layout, mute and text size reset when you close the viewer.

If an older suggestion contains only a quotation, the viewer can restore
the surrounding text when displaying or copying it. It can also recover
missing tip labels from “Careful.” or “Bravo!” and explain simple edits
when a tip only says to compare highlights. Replay uses the same explanation
you see. These adjustments leave the database and Markdown files unchanged.

### Delete one or more results

In the demo, clear any filters, select **#599**, then **Shift-click #597**.
Check that the bottom-left button reads **Delete 3 selected…**. Choose
**No** at the confirmation to keep the examples for the rest of the tour.

![History with #599, #598 and #597 selected and Delete 3 selected at the bottom left](docs/naberius-batch-delete.png)

**Ctrl-click** (**Command-click** on macOS) toggles individual rows.
With the list focused, `Ctrl+A` selects the current page, up to 500 rows.
Use the delete button or press `Delete`. New arrivals stay out of the
selection. Review the confirmation and choose **Yes**. The default is **No**.

**Deletion is permanent in the installed viewer.** Naberius removes the
selected rows and their Markdown files. If you delete the latest result,
`latest.md` updates to the newest remaining review.

## Statistics

### Prompt count

Open **Statistics** and select **Prompt count**. Hover over a day to see its
breakdown or click it to read the reviews. The totals above the calendar
cover your full history. Select **Praise**, **Correction**, **No tip** or
**Disputed** to open those rows.

![August prompt heatmap with 29 prompts on August 25, including 20 praised and 9 corrected](docs/naberius-statistics.png)

### Correct rate

Switch to **Correct rate**. On August 25 in this example, 20 of 29 graded
prompts earned praise, so the day shows **69.0%**. The rate divides praise
by praise plus corrections. **No tip** and **Disputed** count toward activity
and stay out of the rate and category chart. **N/A** means there are no graded prompts.

![Daily correct rates with August 25 selected at 69.0 percent and the all-time rate at 43.6 percent](docs/naberius-correct-rate.png)

Use the arrow keys to move by day or week, `Enter` to open the selected
day and `Home` to return to today. Dates use your computer’s local time.

### Correction categories

Select **Categories** for the displayed month or choose **All time**.
Each labeled correction contributes to one bar. In this example, Grammar
accounts for 48 of August’s 123 labeled corrections. Click that bar to read
the reviews, or use `↑` and `↓` to choose a bar and `Enter` to open it.

![August corrections by category with 48 Grammar, 23 Spelling, 24 Punctuation and Capitalization, and 28 Word Choice](docs/naberius-categories.png)

## Progress and practice

**Progress** compares the last **7 days** or **30 days**, including today,
with the preceding period of the same length. In this sample, the correct
rate rose from 61.3% to 65.0%, a gain of **3.7 percentage points**.

![Progress shows 61 prompts on four active days and six corrections from carry to carries](docs/naberius-progress.png)

### Common changes

Choose **View period** to see every prompt in the selected dates, or
**Top category** to focus on the most frequent correction. Under
**Common changes**, choose `carry → carries` to see the edit in different sentences.

![Six matching reviews show why a crane, a feather, a voice and a train each take the verb “carries”](docs/naberius-common-changes.png)

### Try a practice question

Choose **Practice**. For each pair, press `1` or `2` to pick the version
that matches the saved correction. The questions and answer order vary.

![Question 1 of 5 asks which verb fits “The crane ___ a warning.” The choices are “carry” and “carries.”](docs/naberius-practice.png)

In **#600**, the subject is one crane, so the answer is **carries**.
Naberius explains why his nineteen legions get a different verb.

![Answer 2 highlights “The crane carries a warning” in green. The tip compares one crane with nineteen legions.](docs/naberius-practice-answer.png)

Choose **Open #600** to revisit that review or **Next** to keep practicing.
You can dispute a bad suggestion from its History row.

Practice and Common changes use up to 200 recent short corrections from the
selected period. Practice picks up to five distinct examples and skips
disputed reviews. Your answers stay in memory and leave the correct rate unchanged.

## Activity and diagnostics

Missed a notification? Open **History > Activity** for up to 20 submissions
from the last 24 hours. In the demo, select **#597** and choose **Open review**
to read or replay the saved tip. The row marked **Model request failed**
has no ID because there was no review to save.

![Recent activity shows #597 saved with an expired popup and a separate failed request with no review ID](docs/naberius-activity.png)

With the hook installed, submit the prompt again in Codex to retry a failed
request. The last failure summary stays in `error.txt` after a later success.

### Inspect a review

On Windows, open **Settings > View report** in a fresh demo. The sample shows the
accepted edit from `carry` to `carries`, its category and the tip. After
**Send two samples**, the report follows the newest review.

![Sample diagnostic report for #600 with the API route, accepted decision, grammar edit and spoken tip](docs/naberius-diagnostics.png)

In the installed viewer, diagnostics are off by default. Enable **Keep latest
diagnostic report**, then **Save changes**. After your next prompt, select
**View report**. The report can include private writing.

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

### Voice playback and animation timing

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

### Playback and the viewer on macOS and Linux

Put `src/voice.py` and `cue.wav` in the same folder and run `python3 voice.py`.
macOS uses `afplay`. Linux uses `paplay`, `pw-play`, `aplay` or `ffplay`.
Without the recording, the player uses `say` on macOS or `espeak-ng` or
`espeak` on Linux. Live animation timing follows the words, punctuation
and speaking rate.

For the viewer, put `viewer.pyw`, `naberius_alert.py`, `naberius_store.py`,
`naberius_history.py`, `naberius_panels.py`, `naberius.png`, `voice.py` and
your `history.sqlite3` in a private folder. Close the app before copying history.
Run `python3 viewer.pyw` with Tkinter installed.

## Why Naberius calls you Master

Entry 24 gives Naberius no dialogue. We chose **Master** from two other
passages in *The Goetia*.

[The Magical Circle](https://en.wikisource.org/wiki/The_Lesser_Key_of_Solomon#The_Magical_Circle)
places the word “Master” in the red square at the center of the circle.

In [The Address Unto the Spirit Upon His Coming](https://en.wikisource.org/wiki/The_Lesser_Key_of_Solomon#The_Address_Unto_The_Spirit_Upon_His_Coming),
the human speaker identifies himself to the spirit as “thy master.”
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
