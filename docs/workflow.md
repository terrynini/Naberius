# Naberius review workflow

[Open the interactive walkthrough](naberius-workflow.html) to step through four sample reviews.
If you are reading on GitHub, download the HTML file and open it in a browser.
The walkthrough runs offline with simulated replies.

Codex receives your message unchanged. Naberius asks for individual edits
and a spoken tip, then applies validated edits to a separate copy.

```mermaid
flowchart TD
    A[You submit a prompt] --> B[Codex processes it normally]
    A --> C[Naberius receives a copy]
    C --> Q{Duplicate message in this turn?}
    Q -->|Yes| R[Skip duplicate]
    Q -->|No| D[Reserve message and isolate writing]
    D --> E[API or CLI model]
    E --> F[Structured edits and spoken tip]
    F --> G{Valid edits?}
    G -->|No| H[Retry once]
    H -->|Failed again| I[Keep previous history intact]
    H -->|Valid| J[Apply edits locally]
    G -->|Yes| J
    J --> K{Any changes?}
    K -->|Yes| L[Careful. + explanation]
    K -->|No| M[Bravo! + compliment]
    L --> N[Save review and queue notification in SQLite]
    M --> N
    N --> O[Viewer, notification and speech]
    F -.-> P[Optional diagnostic log]
    G -.-> P
```

<details>
<summary>View the same workflow in ASCII</summary>

```text
[You submit a prompt] --------------------> [Codex processes it normally]
          |
          v
[Naberius receives a copy]
          |
          v
  <Duplicate message?> --- Yes -----------> [Skip duplicate]
          |
       No |
          v
[Reserve message]
          |
          v
[Isolate writing from instructions]
          |
          v
[API or CLI model]
          |
          v
[Structured edits and spoken tip] - - - - > [Optional diagnostic log]
          |                                           ^
          v                                           :
    <Valid edits?> - - - - - - - - - - - - - - - - - -+
          |    |
      Yes |    +--- No ---> [Retry once] ---> Failed again
          |                      |                 |
          |                    Valid               v
          |                      |     [Keep previous history intact]
          v                      |
[Apply edits locally] <----------+
          |
          v
    <Any changes?>
          |    |
      Yes |    +--- No ---> [Bravo! + compliment]
          v                           |
[Careful. + explanation]              |
          |                           |
          +---------------------------+
          |
          v
[Save review and queue notification in SQLite]
          |
          v
[Viewer, notification and speech]
```

</details>

## What to try

| Example | What to look for |
| --- | --- |
| Nested request | The whole message travels in an escaped JSON field. Only two phrases change. The quoted question stays intact. |
| Spoken feedback | The model explains the edit. Naberius adds “Careful.” without discarding the explanation. |
| No changes | An empty edit list keeps every word and triggers “Bravo!” before the compliment. |
| Ambiguous edit | The word “crane” occurs twice. Try the CLI retry with a longer match, then reset and simulate a failed retry. |

Each edit must match exactly once in the original and must not overlap another edit.
These checks establish where to apply a change. They cannot guarantee that the
model chose the right words.

**Show diagnostics** reveals the sample replies and validation decisions.
The walkthrough never reads or changes the installed app.

## How the hook handles a review

Several messages can share one Codex turn. Before contacting a model,
Naberius reserves each message in SQLite using a hash of the session ID,
turn ID and exact text. It skips a matching review already in progress or
saved. A different follow-up in the same turn gets its own review. Without
a turn ID, identical prompts remain independent. A failed or timed-out
review can be retried without retaining unreviewed text.

1. The [hook](../src/naberius.ps1) serializes the full message as `writing`.
   Both routes use the same [response schema](../src/feedback.schema.json).
   A single `category` identifies the main correction explained in the tip.
   An empty edit list requires `category: null`.
2. The [validator](../src/naberius_store.py) locates every match in the untouched
   original. It sorts the edits, rejects overlaps and copies the unchanged gaps
   verbatim. It also checks for lost clauses, clear contradictions between
   the tip and the edit, and a few obvious agreement errors before praise.
   The CLI retry gets the validation reason. If validation fails
   twice, the hook records the reasons in `error.txt` without creating a
   history row, archive or alert.
3. Naberius adds “Careful.” for a change or “Bravo!” for an empty edit list.
   The same spoken line goes to history, the popup and the voice player.
4. To inspect a real review, turn on **Keep latest diagnostic report** under
   **Settings** and save. After submitting a prompt, select **View report**.
   This is off by default. The report may quote private writing.
   See [diagnostic privacy and retention](../SECURITY.md) before enabling it.

## Delivery and review

The review and its pending notification share a transaction. Markdown
copies are written in save order. A locked copy leaves the review available
in History. A notification launch collects all pending reviews from the last
five minutes. Existing reviews from earlier versions start with no pending
notifications.

The viewer marks the popup as speaking when playback starts. Dismissing it
stops only its audio. Activity records the outcome, including muted, missed
and failed playback. Manual replays leave the original outcome unchanged.

Ratings and alternative categories are separate fields. Statistics and
practice ignore disputed grades, while activity still counts their prompts.
The [history queries](../src/naberius_history.py) and
[viewer panels](../src/naberius_panels.py) use only local data.
