# VC Brain design system

The source of truth is `frontend/app/globals.css`. This page explains the reasoning, so that a new screen looks like it belongs without copying an old one.

## The idea

The product keeps four things apart: what a founder claims, what a source shows, what a model infers, and what a partner decides. The interface follows the same rule. It is a quiet ledger in ink on white, and colour appears only when it says something about evidence.

- **Ink is for action.** Primary buttons are near-black (`--button-primary-bg`).
- **Blue is for links and keyboard focus** (`--color-accent`, `--color-focus`). It never decorates.
- **Yellow marker is for sourced passages only.** If text is highlighted, someone can open the page it came from.
- **Green, amber and red are for evidence state.** They always come with a word, because colour alone must not carry meaning.

## Tokens

Tokens have three layers. Change the lowest layer that fits.

1. **Primitive** values (`--primitive-ink-900`, `--primitive-grey-100`) define the palette. Raw colours live only here.
2. **Semantic** values (`--color-text-primary`, `--color-surface-raised`, `--color-focus`) give a colour a job.
3. **Component** values (`--button-primary-bg`) exist where a shared control needs its own state.

Do not write a hex value in a component selector. An undefined variable fails silently in CSS, so check a new name against the `:root` block.

## Type

| Use | Face |
| --- | --- |
| Everything in the interface | Libre Franklin (`--font-sans`) |
| Words quoted from a deck or a source | Source Serif 4 (`--font-source`) |
| Memo Markdown, keyboard keys and code | The system monospace face |

The serif is a signal, not a style. A reader learns that serif text was written by somebody else, so do not use it for headings or for our own copy.

## Layout

- The workspace has a sidebar, a list and a record. On a phone the record replaces the list, and "All companies" goes back.
- Each screen has one `h1` that names it, and at most one primary button in its header.
- Cards do not go inside cards. Use a rule or space to separate parts of a card.
- Wide tables scroll in their own container or turn into stacked rows (`data-label`). The page itself never scrolls sideways, down to 320 pixels.
- Comfortable and compact spacing change spacing only. They never hide a control or change wording.
- There is one light theme.

## No dead ends

Every state must offer a next step that works for the person who sees it.

| State | What it must offer |
| --- | --- |
| Empty list | The action that fills it, or, for a viewer, who can |
| No results | A way to clear the filters |
| Request failed | Retry, and a sentence that says whether work was lost |
| Session ended | Sign in again |
| Removed from a workspace | Other workspaces, or a different account |
| Service starting | An automatic retry that says it is happening |
| Unknown address, crash | `app/not-found.tsx`, `app/error.tsx`, `app/global-error.tsx`: a retry and a way home |

Error pages never show a stack trace or an exception message. `error.tsx` shows the reference code that Next.js also writes to the server log.

## Words

- Say what happened, then what to do. Name controls by what they do: "Filter", not "Submit".
- Do not claim more than the evidence allows. "Checked, no indexed results" is not the same as "nothing found".
- Do not present sample data as real. Illustrations are labelled as illustrations.

## Accessibility

- Keep keyboard focus visible, and return it to the control that opened a dialog.
- `prefers-reduced-motion` turns transitions off. No state change may depend on motion.
- The stage map is a second view of the company list. Anything it can do, the list can do.

## Checking a change

`npm run test:e2e` drives every flow and compares reference images in `frontend/e2e/visual-regression.spec.ts-snapshots`. When a visual change is intended, look at the new image before you save it with `--update-snapshots`.
