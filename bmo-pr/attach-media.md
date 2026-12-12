# Attach media to a PR

This file is the only place that defines how screenshots and videos get to GitHub. Media goes up as **PR attachments**, through `gh --attach` or `gh image`, and GitHub serves it from `https://github.com/user-attachments/assets/…`.

**Hard rule:** media goes only into PR attachments. Never host media any other way: no GitHub releases or prereleases, no git tags, no gists, no commits on any branch, and no outside file hosts. When neither upload path below works, the evidence is `Skipped`. That counts as a finished result, not a problem to route around.

## 1. Pick the upload path

Use the first one that is available:

- **Path A — `gh` 2.99.0 or later:** `gh pr create --help | grep -q -- '--attach' && gh auth status`
- **Path B — `gh image` extension:** `gh extension list | grep -q gh-image && gh auth status`

When neither is available, write `- **Screenshots/Recording:** Skipped — no PR attachment upload path (needs gh 2.99+ or gh-image)` in the Verification section (placed per [`references/body-format.md`](references/body-format.md)), omit the media section, mention it in the chat summary, and stop reading this file.

**Done:** Path A or Path B is chosen, or a `Skipped` line is in the Verification section.

## 2. Embed and upload

Place all attached screenshots and videos in the **media section** (outside `More details`, under `## Screenshots & recordings` at the same heading level as `## Merge risk`, or under the repository template's own media heading, per [`references/body-format.md`](references/body-format.md)):

- **Path A:** Use the same absolute path in both the body file and `--attach "<path>"` (avoid `~` or relative paths). In the body file, refer to each local file with image syntax: `![before](<path>.png)` for a still, and `![before](<path>.mp4)` for a video, with a blank line above and below the video so it is a paragraph of its own. Pass one `--attach "<path>"` per file to `gh pr create` or `gh pr edit`. `gh` rewrites each matching reference to its `user-attachments` URL, and a video alone in its paragraph becomes the bare URL that GitHub plays. A file the body doesn't reference with that exact path and image syntax is appended at the end of the body instead, and its local path stays in the body.
- **Path B:** Run `gh image "<path>"` for each file. Paste the Markdown it returns into the body before you publish.

Use a table for before/after stills: `| Before | After |`.

## 3. Verify

Run `gh pr view <n> --json body -q .body`.

**Done:** Every piece of media in the body is a `user-attachments` URL in its place in the media section: no local path is left (no `.png`, `.mp4`, `.webm` or `.mov` path), and no `user-attachments` URL is appended at the end of the body outside the media section. When a video upload didn't produce a URL, delete that line, keep the stills, and add `Video not attached — upload path rejected it`.
