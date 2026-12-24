# Design System Foundation — Xerox Print Management Platform

Phase 1 establishes the visual identity, tokens, themes, typography, and reusable CSS foundation for the platform. No application pages or business logic are implemented yet.

## 1. Visual Direction & Theme Scoping

Both portals share the same **Corporate Cobalt (`#1E40AF` / `#2563EB`)** brand identity, typography, spacing grid, radii, and component anatomy.

| Surface | Theme Attribute | Style Direction |
| :--- | :--- | :--- |
| Student Portal | `data-theme="light"` (default `:root`) | Clean white (`#FFFFFF`) cards on subtle off-white (`#F7F8FA`) canvas with slate neutrals |
| Admin Dashboard | `data-theme="dark"` | Deep navy-charcoal canvas (`#0B0F19`), layered charcoal-navy surfaces (`#111827`, `#161F30`, `#1A2438`) |

Apply `data-theme="dark"` to the admin layout shell (or `document.documentElement` via `applyThemeMode('dark')`). Because every component stylesheet consumes semantic variables rather than raw palette values, components adapt automatically across both themes.

## 2. Typography

- **Primary Sans-Serif:** `Inter` (weights `400`, `500`, `600`, `700`) with system UI fallbacks.
- **Monospace:** `JetBrains Mono` (weights `400`, `500`, `600`) for job IDs, page ranges (e.g., `1-5, 8`), and tabular numeric alignment.
- **Scale:** Restrained corporate scale from `11px` overline to `28px` display (`24px` `h1`, `20px` `h2`, `17px` `h3`, `14px` body).
- Apply `.ds-tabular` to prices, page counts, copy counts, and financial columns so digits align vertically.

## 3. Architecture & Cascade Order

Styles are organised under `src/design-system/` and loaded via ordered CSS `@layer` declarations in `src/design-system/index.css`:

1. `reset` — `base/reset.css`
2. `tokens` — `tokens/palette.css`, `typography.css`, `spacing.css`, `radii.css`, `shadows.css`, `motion.css`, `z-index.css`, `icons.css`
3. `themes` — `themes/light.css`, `themes/dark.css`
4. `base` — `base/typography-base.css`, `base/accessibility.css`
5. `components` — `components/buttons.css`, `forms.css`, `cards.css`, `tables.css`, `dropdowns.css`, `status.css`, `notifications.css`, `loaders.css`, `empty-states.css`, `modals.css`, `print-options.css`
6. `utilities` — reserved for future component-specific layout helpers

## 4. Xerox Domain Status Conventions

### Printer Status

| State | CSS Class | Colour Meaning |
| :--- | :--- | :--- |
| Online | `.ds-badge.ds-printer-online` | Emerald (ready) |
| Offline | `.ds-badge.ds-printer-offline` | Neutral slate (disconnected) |
| Busy | `.ds-badge.ds-printer-busy` | Amber (processing job) |
| Error | `.ds-badge.ds-printer-error` | Crimson (fault / intervention needed) |

### Print Job Status

| State | CSS Class | Colour Meaning |
| :--- | :--- | :--- |
| Uploaded | `.ds-badge.ds-job-uploaded` | Neutral slate |
| Payment Pending | `.ds-badge.ds-job-payment-pending` | Amber |
| Paid | `.ds-badge.ds-job-paid` | Teal (distinct from queued/completed) |
| Queued | `.ds-badge.ds-job-queued` | Corporate cobalt info |
| Printing | `.ds-badge.ds-job-printing` | Deep indigo (actively printing) |
| Completed | `.ds-badge.ds-job-completed` | Emerald |
| Failed | `.ds-badge.ds-job-failed` | Crimson |

## 5. Printing Options & Pricing Foundations

`src/design-system/components/print-options.css` provides reusable classes for future configuration components:

- **Black & White / Colour:** `.ds-option-grid`, `.ds-option-card`, `.ds-print-swatch-bw`, `.ds-print-swatch-colour`
- **Number of Copies:** `.ds-stepper`, `.ds-stepper-btn`, `.ds-stepper-value`
- **Page Range:** `.ds-page-range-input` (monospace + tabular numerals)
- **Single-sided / Double-sided:** `.ds-segmented` / `.ds-segmented-item` or `.ds-option-card`
- **Price Breakdown:** `.ds-price-summary`, `.ds-price-row`, `.ds-price-value`, `.ds-price-total-row`, `.ds-price-total-amount`

## 6. Design Guardrails

- 4px spacing grid (`--space-1` through `--space-16`)
- Disciplined border radii (`6px` controls, `8px` cards/tables, `10px` modals, `9999px` dots/badges only)
- Consistent icon sizing (`14px` xs, `16px` sm, `20px` md, `24px` lg, `32px` xl, stroke `1.75`)
- No glassmorphism, no excessive gradients, no decorative animations, respects `prefers-reduced-motion`

