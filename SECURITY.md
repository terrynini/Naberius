# Security

Naberius sends each submitted local Codex prompt to a second model.
The API route uses your API key. The fallback route uses your Codex CLI login.
If the first review is incomplete, the hook may submit the original writing
to the CLI once more. It keeps the failed response out of the history.

Naberius stores each original prompt and result in a local SQLite database.
It also writes one Markdown file for each result.
Do not upload `%USERPROFILE%\.codex\naberius` to GitHub.

The installer never copies the key, database, or results into this repository.
The Settings page and the key setup script use Windows DPAPI for the current user.
The viewer masks new keys and never decrypts the saved key. It stores only the
review mode, API model ID and optional diagnostic preference in `settings.json`.
Saving settings makes no network request.
Removing a saved key leaves environment variables and the key in your OpenAI account unchanged.
Choose **CLI only** to disable direct API requests from Naberius.

Diagnostics are off by default. When enabled, `diagnostics.json` contains
the latest review ID, timestamp, route, validation decisions and model replies.
The report omits the request, headers and malformed JSON. It withholds replies
that resemble OpenAI keys or bearer credentials. Replies can still contain
private text, so keep the file local. Git ignores it. Disabling diagnostics
or deleting the associated history entry removes the report. Reports older than
24 hours are removed on the next viewer launch or report read.

The SQLite code uses bound parameters for values.
The viewer shows plain text. The Markdown files escape prompt and feedback text.
The player checks the original and suggested wording locally to distinguish
praise from corrections. It sends the reviewed feedback to the local speech
engine through standard input. The speech command contains no user text.
A tip may quote the original text. Other people nearby may hear it.
When an older record has no usable tip, the viewer speaks a fixed message.
The separate test cue also speaks a fixed phrase.
The installer generates `cue.wav` locally. Git ignores it, and no API key or prompt
text is stored in the audio file. Copy only that file when moving the voice cue.
Deleting results removes the confirmed database rows and their saved Markdown files.
This action does not erase old backups or guarantee forensic removal from the disk.

If you disclose an API key, revoke it and create a new key.
