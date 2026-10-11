# README validation checklist

Work through this after pushing the README to GitHub, on the rendered page at [github.com/mokshkhokawat10-art/TRACE](https://github.com/mokshkhokawat10-art/TRACE), not in a local preview.

## Facts

- [ ] `README.md` contains no `TODO(verify)` placeholders.
- [ ] Every command in **Getting Started** and **Testing** was run in a clean checkout and worked.
- [ ] Every environment variable listed is read by the code. Nothing is missing from `backend/.env.example`.
- [ ] Every badge describes something real. No invented test counts, coverage, downloads or stars.
- [ ] `http://127.0.0.1:5173/` is described as a local address, never as a public demo.
- [ ] The License section matches the repository. There is no `LICENSE` file yet: when one is added, update the section and add a license badge.

## Navigation

- [ ] Each header button (Features, Architecture, Installation, Screenshots) jumps to its section.
- [ ] Every link in **Contents** lands on the right heading. GitHub generates anchors in lowercase with spaces turned into hyphens.
- [ ] The diagram link `#2--repository-analysis-workflow` resolves. GitHub keeps the double hyphen left by the `·`.
- [ ] Links to `docs/technical-reference.md` open the technical reference, including `#17-running-the-tests`.
- [ ] *Back to top ↑* in the footer returns to **Contents**.

## Rendering

- [ ] All `<details>` sections expand, and their Markdown (tables, code, lists) renders inside them.
- [ ] All three Mermaid diagrams render with no syntax-error box.
- [ ] `assets/architecture-overview.svg` and the `assets/nav/*.svg` buttons display (GitHub serves SVG as images).
- [ ] Clicking a screenshot opens it at full size.
- [ ] GitHub alerts (`> [!NOTE]`) render as styled callouts.
- [ ] Task-list checkboxes render in the roadmap.

## Themes and devices

- [ ] Read the page in GitHub **light** and **dark** themes. The banner, buttons and diagrams stay legible in both.
- [ ] Check the GitHub mobile view: the banner scales and tables scroll horizontally without breaking.

## Assets

- [ ] Screenshots are real captures of the running app, with no private code visible.
- [ ] Each screenshot is under ~1 MB, and any GIF is under ~10 MB.
- [ ] Every image has meaningful `alt` text.
- [ ] The AI Investigation screenshot is labelled **MOCK PROVIDER** for as long as it shows the mock provider.

## Optional captures

The six screenshots in `assets/screenshots/` were captured from the running app on 2026-10-12 (1920×1080, analyzing Flask, mock AI provider). Not captured yet:

| File | View | State |
|:--|:--|:--|
| `assets/screenshots/ai-investigation.png` | AI Investigation | Recapture with a real provider once credentials are configured, then drop the MOCK PROVIDER label |
| `assets/demo/trace-walkthrough.gif` | Full flow | Open → Analyze → Architecture → Source → Ask; embed it in **Live demonstration** once it exists |

### Capture guidelines

- Use a browser window of about 1920×1080, then crop the browser chrome.
- Analyze an open-source repository. Never capture private code.
- Dismiss notifications first, and make sure the backend shows as online.
- Analyze from a short path (for example `C:\Projects\<name>`): the Overview shows the full repository path.
- Export PNGs under about 1 MB each, and keep GIFs short (≤ 20 s).

[← Back to README](../README.md)
