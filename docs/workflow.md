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
    C --> D[Isolate writing from instructions]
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
    L --> N[Save to SQLite]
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
[Save to SQLite]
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

1. The [hook](../src/naberius.ps1) serializes the full message as `writing`.
   Both routes use the same [response schema](../src/feedback.schema.json).
2. The [validator](../src/naberius_store.py) locates every match in the untouched
   original. It sorts the edits, rejects overlaps and copies the unchanged gaps
   verbatim. If validation fails twice, there is no new row, archive or alert.
3. Naberius adds “Careful.” for a change or “Bravo!” for an empty edit list.
   The same spoken line goes to history, the popup and the voice player.
4. To inspect a real review, turn on **Keep latest diagnostic report** under
   **Settings** and save. After submitting a prompt, select **View report**.
   This is off by default. The report may quote private writing.
   See [diagnostic privacy and retention](../SECURITY.md) before enabling it.
