# Scenario format

A scenario is JSON. Paths and commands run from the scenario file's folder.

| Key | Meaning |
|---|---|
| `title` | Shown at the top of the panel and on the end card. Name the PR and the claim, e.g. `#3464 My Documents shows a retry screen when the case fails to load`. |
| `secrets` | Names of env vars the run needs, such as passwords or tokens. The run stops if any is missing. Their values are masked everywhere. |
| `mask` | Extra regexes to mask in the panel, for example IDs that look like personal data. JWTs are always masked. |
| `setup` | Shell commands run before the browser opens: reset, then seed. Any non-zero exit stops the run. |
| `login` | Steps run off camera before recording starts, usually the sign-in. The recording starts signed in (cookies, local storage and IndexedDB carry over), so the video opens on the page that matters. |
| `warmup` | Paths opened off camera after `login`, so a dev server compiles them before the video starts. Leave it out when the scenario tests a failed load: the visit can fill the app's caches. |
| `teardown` | Shell commands run after recording. Their failures are ignored. |
| `clock` | `{ "fixedTime": "2027-02-15T10:00:00-06:00", "timezoneId": "America/Chicago" }`. Sets the browser's clock and time zone before `login`, so date-driven UI (a holiday notice, a deadline banner) shows on any day the run happens. It uses Playwright's [clock API](https://playwright.dev/docs/clock) and moves only the browser: when the server decides the date, fake it in `setup` or record a Blocked line. `timezoneId` is optional. |
| `viewport` | `{ "width", "height" }`. The default is 1280×800, which keeps the captions readable in a PR's video player. |
| `steps` | Run in order. Each one is drawn in the panel. |

Every step takes a `label`. It replaces the selector or code in the panel, and on a step with an `assert` it is the line shown in the caption, on the end card and in `<side>.json`. Write it as the claim a reviewer checks ("No drop zone, same as the server"), never as the code.

Timing:

- `pauseMs` (default 1200) is reading time on the video after a step. It is added as a frozen frame when the video is encoded, so it costs no run time. Without ffmpeg the run waits for real, and with `--video off` it doesn't wait at all.
- To wait for the app (an error screen after retries, a toast, a slow list), use an `until` step or `waitMs`. Those cost real time.

## Steps

| Step | Effect | `assert` scope |
|---|---|---|
| `{ "note": "…" }` | Adds a caption. | |
| `{ "goto": "/path" }` | Opens a path relative to `--base-url`. | |
| `{ "fill": "<selector>", "value": "…" }` or `"secret": "NAME"` | Types into a field. A `secret` must be listed in `secrets`. | |
| `{ "click": "<selector>", "waitFor": "/url-part" }` | Clicks. `waitFor` is optional; without it the step waits for the network to go idle. | |
| `{ "press": "Enter", "on": "<selector>" }` | Presses a key. | |
| `{ "until": "<selector>", "timeout": 15000 }` | Waits until the selector shows, for example `text=Unable to load documents`. | |
| `{ "block": { "method", "urlIncludes", "bodyIncludes", "status", "body" } }` | Fails matching requests until `unblock`: with `status`, they get that response (and `body`); without it, a network error. Use it to record error and retry screens without code changes. Put it before the `goto` that loads the page. | |
| `{ "block": { "ws": true, "urlIncludes", "messageIncludes", "reply" } }` | For a WebSocket (GraphQL subscriptions, for example). Without `messageIncludes`, matching sockets are closed. With it, matching client messages are answered with `reply` (`$id` becomes the message's `id`), or dropped when there's no `reply`. | |
| `{ "unblock": true }` | Lifts every block. | |
| `{ "screenshot": "name", "fullPage": false }` | Saves `name-<side>.png` with the panel hidden. | |
| `{ "capture": "name", "match": { "method", "urlIncludes", "header" }, "click": "<selector>" }` | Saves the next matching request: method, URL, headers, and body. This is DevTools' **Copy as fetch**. | |
| `{ "replay": "name", "edit": "body.id = 'x'" }` | Re-sends a captured request from inside the page, like pasting into the console. `edit` is JS that changes `body`, which is parsed JSON when it parses and text when it doesn't. | `status`, `text` |
| `{ "eval": "<js>" }` | Runs JS in the page. | `value` |
| `{ "run": "<shell>", "label": "…" }` | Runs any command: a DB query, a CLI, an HTTP call, a log grep. Output that is a JSON array of objects is drawn as a table. | `code`, `stdout`, `stderr`, `rows` |

Each `assert` is a JS expression over the scope listed in the table. Its verdict goes into `<side>.json`.

The panel masks secret values, JWTs, the scenario's `mask` patterns and the query of any signed URL (storage downloads, presigned uploads), and it shortens request and response bodies.

## Error screen example: the request fails, then Retry works

```json
{
  "title": "#3464 My Documents shows a retry screen when the case fails to load",
  "secrets": ["E2E_PASSWORD"],
  "setup": ["./seed.sh"],
  "login": [
    { "goto": "/login" },
    { "fill": "#email", "value": "evidence@example.test" },
    { "fill": "#password", "secret": "E2E_PASSWORD" },
    { "click": "button:has-text('Log in')", "waitFor": "/app" }
  ],
  "steps": [
    { "note": "The case service is down" },
    { "block": { "method": "POST", "bodyIncludes": "getCase", "status": 500 }, "label": "Case request fails" },
    { "goto": "/documents" },
    { "until": "text=Unable to load documents", "label": "Error screen appears" },
    { "eval": "!!document.querySelector('button')?.innerText.includes('Retry')", "assert": "value === true", "label": "Error screen offers Retry" },
    { "note": "The case service is back" },
    { "unblock": true },
    { "click": "button:has-text('Retry')", "label": "Click Retry" },
    { "until": "text=My Documents", "label": "Case loads" }
  ]
}
```

To make a DB query render as a table, have it output a JSON array. For Postgres:
`psql "$DATABASE_URL" -XAtc "SELECT coalesce(json_agg(t),'[]') FROM (SELECT …) t"`

## Date-driven example: a holiday notice

```json
{
  "title": "Support card says the team is closed on a holiday",
  "clock": { "fixedTime": "2027-02-15T10:00:00-06:00", "timezoneId": "America/Chicago" },
  "secrets": ["E2E_PASSWORD"],
  "login": [
    { "goto": "/login" },
    { "fill": "#email", "value": "evidence@example.test" },
    { "fill": "#password", "secret": "E2E_PASSWORD" },
    { "click": "button:has-text('Log in')", "waitFor": "/app" }
  ],
  "steps": [
    { "note": "The browser's clock reads a company holiday" },
    { "goto": "/app" },
    { "click": "[aria-label='Help']", "label": "Open the help menu" },
    { "until": "text=back on", "label": "Support card shows the closed notice" },
    { "screenshot": "holiday-card" }
  ]
}
```

## Web example: replaying a request with another user's ID

```json
{
  "title": "Users cannot archive another user's document",
  "secrets": ["E2E_PASSWORD_ATTACKER"],
  "setup": ["psql \"$DATABASE_URL\" -X -v ON_ERROR_STOP=1 -f reset.sql -f seed.sql"],
  "login": [
    { "goto": "/login" },
    { "fill": "input[name=email]", "value": "attacker@example.test" },
    { "fill": "input[name=password]", "secret": "E2E_PASSWORD_ATTACKER" },
    { "click": "button[type=submit]", "waitFor": "/dashboard" }
  ],
  "steps": [
    { "run": "./q.sh \"SELECT id, archived_at FROM documents WHERE id = 'victim-doc'\"", "label": "Victim document" },
    { "goto": "/documents" },
    { "capture": "archiveOwn", "match": { "method": "POST", "urlIncludes": "/documents" }, "click": "[data-id=own-doc] >> text=Archive" },
    { "replay": "archiveOwn", "edit": "body.documentId = 'victim-doc'", "label": "Replaying archive for victim document is rejected", "assert": "status >= 400" },
    { "run": "./q.sh \"SELECT id, archived_at FROM documents WHERE id = 'victim-doc'\"", "label": "Victim document stays unarchived", "assert": "rows[0].archived_at === null" }
  ]
}
```

## Non-browser example: a CLI or data change

Without `goto` steps, the panel fills the screen and the video works like a terminal recording.

```json
{
  "title": "Backfill sets missing slugs without touching existing ones",
  "setup": ["./reset-and-seed.sh"],
  "steps": [
    { "run": "./q.sh \"SELECT id, slug FROM posts ORDER BY id\"", "label": "Posts before backfill" },
    { "run": "yarn backfill:slugs --dry-run=false", "label": "Backfill exits 0", "assert": "code === 0" },
    { "run": "./q.sh \"SELECT id, slug FROM posts ORDER BY id\"", "label": "Every post has a slug after backfill", "assert": "rows.every(r => r.slug)" }
  ]
}
```
