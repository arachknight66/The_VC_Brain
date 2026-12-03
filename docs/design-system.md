# VC Brain design tokens

The app shell defines the current design source of truth in `frontend/app/globals.css`. Tokens use three layers so a visual adjustment does not require changing each component:

1. **Primitive** values define palette colors and are the only place to add raw brand colors.
2. **Semantic** values give those colors a role, such as primary text, raised surface, action, warning, or focus. The dark theme overrides this layer.
3. **Component** values define shared behavior for controls and cards, including primary/secondary button states.

## Direction

Use warm ivory surfaces and graphite dark surfaces, with electric lime for focus and primary actions. The tone should feel lively and exploratory while keeping evidence, dates, confidence, and decisions easy to scan. Use the existing Geist typeface and preserve readable contrast. Use text and icons with status colors; color alone must not carry meaning.

## Token groups

| Group | Examples | Use |
| --- | --- | --- |
| Primitive colors | `--primitive-ivory-50`, `--primitive-graphite-950`, `--primitive-lime-400` | Palette definitions only |
| Semantic colors | `--color-text-primary`, `--color-surface-raised`, `--color-action`, `--color-focus` | Application-wide meaning and theme changes |
| Spacing | `--space-1` through `--space-8` | Layout gaps and padding |
| Typography | `--typeface-sans`, `--typeface-mono`, `--font-size-body`, `--line-height-body` | Reading hierarchy and code/data treatment |
| Shape and motion | `--radius-control`, `--radius-card`, `--radius-dialog`, `--motion-fast`, `--motion-standard` | Consistent control geometry and transitions |
| Component colors | `--button-primary-bg`, `--button-secondary-hover-bg`, `--card-bg` | Reusable control and card variants |

The legacy aliases (`--ink`, `--muted`, `--surface`, `--blue`, and related names) remain during component migration. New UI should use semantic or component tokens directly. Do not add new palette hex values to component selectors; add a primitive and semantic mapping instead. Keep any one-off visualization colors distinct from evidence-state colors and label them in the chart.

## Interaction and density

- Preserve visible keyboard focus. `--color-focus` is the shared focus color.
- Keep hover, disabled, error, success, and loading states explicit. Disabled actions retain a visible explanation where the user can recover.
- Respect `prefers-reduced-motion`; do not make motion necessary to understand a state change.
- Comfortable and compact density change spacing, not text meaning or available controls.
- A map or visualization can support discovery, but all critical actions must remain available in a keyboard-accessible list or form.

## Adding a component

Define component tokens when a shared component needs independent state styling. Keep the semantic alias responsible for light/dark adaptation, then consume component tokens in the selector. Add a source-contract assertion for important token relationships and verify the resulting component in both themes before using it across workflows.
