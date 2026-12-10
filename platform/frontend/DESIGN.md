---
name: AI Security Plane
description: A commit graph on paper. Ink for structure, colour only for state.
colors:
  paper: "#fafaf9"
  ink: "#171716"
  ink-800: "#2e2e2c"
  ink-600: "#52514d"
  ink-500: "#6b6a66"
  ink-400: "#8a8985"
  ink-300: "#b5b4af"
  ink-200: "#dcdbd7"
  ink-150: "#e7e6e3"
  ink-100: "#f1f0ed"
  sheet: "#ffffff"
  graphite-text: "#5f5e5a"
  sidebar-paper: "#f4f3f1"
  passed-green: "#1f7a4d"
  medium-amber: "#a15c07"
  finding-red: "#b42318"
  high-rust: "#c2410c"
  night-ground: "#121211"
  night-card: "#1a1a19"
  night-popover: "#1f1f1d"
  night-surface: "#242422"
  night-accent: "#2a2a28"
  night-border: "#2c2c2a"
  night-input: "#363633"
  night-sidebar: "#0e0e0d"
  night-ink: "#ecebe8"
  night-graphite-text: "#a3a29d"
  night-passed-green: "#4ead7c"
  night-medium-amber: "#d9a04a"
  night-finding-red: "#f0705f"
  night-high-rust: "#ec8a52"
typography:
  display:
    fontFamily: "Schibsted Grotesk, Geist, system-ui, sans-serif"
    fontSize: "4.25rem"
    fontWeight: 500
    lineHeight: 1.02
    letterSpacing: "-0.035em"
  headline:
    fontFamily: "Schibsted Grotesk, Geist, system-ui, sans-serif"
    fontSize: "3rem"
    fontWeight: 500
    lineHeight: 1.05
    letterSpacing: "-0.03em"
  page-title:
    fontFamily: "Schibsted Grotesk, Geist, system-ui, sans-serif"
    fontSize: "1.75rem"
    fontWeight: 500
    lineHeight: "2.25rem"
    letterSpacing: "-0.02em"
  title:
    fontFamily: "Schibsted Grotesk, Geist, system-ui, sans-serif"
    fontSize: "1.125rem"
    fontWeight: 500
    lineHeight: "1.75rem"
  card-title:
    fontFamily: "Schibsted Grotesk, Geist, system-ui, sans-serif"
    fontSize: "1rem"
    fontWeight: 500
    lineHeight: "1.5rem"
  body-site:
    fontFamily: "Schibsted Grotesk, Geist, system-ui, sans-serif"
    fontSize: "15px"
    fontWeight: 400
    lineHeight: "1.75rem"
  body:
    fontFamily: "Schibsted Grotesk, Geist, system-ui, sans-serif"
    fontSize: "0.875rem"
    fontWeight: 400
    lineHeight: "1.25rem"
  label:
    fontFamily: "Schibsted Grotesk, Geist, system-ui, sans-serif"
    fontSize: "0.75rem"
    fontWeight: 400
    lineHeight: "1rem"
  data:
    fontFamily: "Geist Mono, ui-monospace, monospace"
    fontSize: "0.75rem"
    fontWeight: 400
    letterSpacing: "0"
    fontFeature: "tnum"
rounded:
  sm: "6px"
  md: "8px"
  lg: "10px"
  xl: "14px"
  full: "9999px"
spacing:
  card-sm: "12px"
  card: "16px"
  grid-gap: "24px"
  gutter-mobile: "16px"
  gutter: "24px"
  section: "96px"
  section-lg: "128px"
  container: "80rem"
components:
  button-primary:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.paper}"
    typography: "{typography.body}"
    rounded: "{rounded.lg}"
    height: "32px"
    padding: "0 10px"
  button-outline:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    rounded: "{rounded.lg}"
    height: "32px"
    padding: "0 10px"
  site-cta:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.paper}"
    rounded: "{rounded.lg}"
    height: "48px"
    padding: "0 20px"
  site-cta-hover:
    backgroundColor: "{colors.ink-800}"
  filter-toggle:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    typography: "{typography.label}"
    rounded: "{rounded.md}"
    height: "28px"
  filter-toggle-pressed:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.paper}"
  status-badge-ok:
    textColor: "{colors.passed-green}"
    typography: "{typography.label}"
    rounded: "{rounded.md}"
    padding: "2px 6px"
  status-badge-warning:
    textColor: "{colors.medium-amber}"
    rounded: "{rounded.md}"
    padding: "2px 6px"
  status-badge-error:
    textColor: "{colors.finding-red}"
    rounded: "{rounded.md}"
    padding: "2px 6px"
  status-badge-neutral:
    textColor: "{colors.graphite-text}"
    rounded: "{rounded.md}"
    padding: "2px 6px"
  card:
    backgroundColor: "{colors.sheet}"
    textColor: "{colors.ink}"
    rounded: "{rounded.xl}"
    padding: "{spacing.card}"
---

# Design System: AI Security Plane

Scope: `platform/frontend`. Two token scopes share one world: the app (`src/app/globals.css`, `:root` and `.dark`) and the marketing site (`src/app/product/site-tokens.css`, scoped to `.aiscp-site`, light only). Everything below is read from shipped code unless marked **Unverified**. Contrast ratios are computed from the token hexes (WCAG 2.x). **Unverified:** rendered output was not sampled in a browser for this pass (dark mode, the three.js hero and overlay shadows are recorded from source only); the state-colour tonal ramps in the sidecar are synthesized for the panel, not project tokens.

## Overview

**Creative North Star: "The Branch Graph"**

The product is drawn as a commit graph on paper. A finding forks off the main line, gathers proposal and verdict commits, and merges back only when the user clicks. On the site this is literal: a 3D graph in the hero, a parallaxed rail beside each inner-page title, a hollow merge ring at the close. In the app it is quieter: the brand mark is a fork-and-merge glyph, and the sidebar's active item carries a short ink rail.

The ground is warm off-white paper, the structure is a slightly warm graphite ramp, and ink (near-black) draws rails, nodes and the single primary action. Colour carries no brand. It appears only to say something happened: red for findings and failures, green for passed and merged, amber for medium and warnings. Depth comes from surface steps and hairlines, not shadows. Type is one grotesk at two weights; mono is a data voice, never a costume.

The app is denser and stiller than the site. It keeps the same palette and type, uses weights 400 and 500 only, sentence case throughout, and turns the ramp around for dark mode rather than inventing a second palette.

**Key Characteristics:**
- Paper ground, graphite ramp, ink for structure and the primary action.
- Colour is state, never decoration.
- Status is icon + text; severity is dot + text. Never colour alone.
- One family (Schibsted Grotesk), weights 400 and 500; Geist Mono only for SHAs, paths, rule IDs, counts.
- Flat surfaces; depth from tone steps and 1px borders.
- Site motion is scroll-scrubbed; the app barely moves.

## Colors

A neutral, very slightly warm graphite ramp on paper, with three state hues held back for meaning.

### Primary
- **Ink** (`ink`): primary buttons and the site CTA, rails and nodes in the graph, the focus ring (`--ring`), pressed filter toggles, the sidebar active rail. In dark mode the role flips to **Night Ink** (`night-ink`) with Ink as its foreground.

### Neutral
- **Paper** (`paper`): page ground in both scopes; foreground on Ink.
- **Sheet** (`sheet`): cards and popovers (light). The one step up from Paper; tinted site sections use it too (`bg-card`).
- **Graphite Text** (`graphite-text`): muted foreground, descriptions, timestamps. Measured 6.21:1 on Paper.
- **Ink 100** (`ink-100`): secondary/muted/accent fills, hover wash.
- **Ink 150** (`ink-150`): borders and hairlines; site horizontal-scroll track.
- **Ink 200** (`ink-200`): input borders; site panel ring.
- **Ink 300** (`ink-300`): site rail colour (`--site-rail`), link underline at rest, 3D rail.
- **Ink 400** (`ink-400`): hollow "did not run" nodes, problem-list markers, `chart-3`.
- **Ink 500 / 600 / 800**: site-scope neutral status (500), low severity and `chart-2` (600), commit nodes and CTA hover (800).
- **Sidebar Paper** (`sidebar-paper`): the app sidebar, one step below Paper.

The site scope defines the ramp as `--ink-50 … --ink-950` and maps the semantic layer onto it; the app scope hard-codes the same hexes. They are the same values, with one drift: `status-neutral` is Graphite Text in the app but Ink 500 on the site. Keep them in step.

### State (light)
- **Finding Red** (`finding-red`): `destructive`, `status-error`, `severity-critical`, finding nodes. 6.29:1 on Paper.
- **High Rust** (`high-rust`): `severity-high` only. 4.96:1.
- **Medium Amber** (`medium-amber`): `status-warning` and `severity-medium`. 4.97:1.
- **Passed Green** (`passed-green`): `status-ok`, passed nodes, merged. 5.09:1.
- Low severity uses Ink 600 (7.61:1); info severity uses Ink 500 `#6b6a66` (about 5.2:1, AA). In dark mode info stays `#8a8985`.

### Dark ("the graphite ramp after dark")
Ground `night-ground`, card `night-card`, popover `night-popover`, secondary/muted `night-surface`, accent `night-accent`, border `night-border`, input `night-input`, sidebar `night-sidebar` (darker than the ground, mirroring light). Text `night-ink`, muted `night-graphite-text` (7.33:1 on ground). State lifts for legibility: `night-finding-red` 6.42:1, `night-high-rust` 7.43:1, `night-medium-amber` 8.10:1, `night-passed-green` 6.78:1; info stays Ink 400 (5.35:1). Charts run the ramp in reverse. Theme is `next-themes`, `class` attribute, default `system`. The marketing scope declares `color-scheme: light` and has no dark variant.

### Named Rules
**The Colour Is State Rule.** No hue appears unless it reports a state. Brand, emphasis, links and selection are ink. Red means a finding or failure, green means passed or merged, amber means medium or warning. Nothing else.

**The One Ramp Rule.** Dark mode is the same graphite ramp inverted, not a new palette. New surfaces pick from the existing steps.

## Typography

**Display / Body Font:** Schibsted Grotesk (`--font-site`, loaded at 400/500/600), falling back to Geist then system-ui. `font-sans` and `font-heading` both resolve to it.
**Data Font:** Geist Mono (`--font-geist-mono`), tabular numerals.

**Character:** A grotesk with newspaper bones, set tight at display sizes and plain at reading sizes. Stylistic sets `ss01` and `cv11` are on globally.

### Hierarchy
- **Display** (500, 2.75rem mobile → 3.75rem sm → 4.25rem/4.5rem lg, line-height 1.02, -0.035em, `text-balance`): site hero and page-hero H1, the close headline. Measure capped (15ch–20ch on the home hero).
- **Headline** (500, 2.25rem → 3rem sm, 1.05, -0.03em): site section H2, max-width 48rem.
- **Page title** (500, 1.75rem, 2.25rem line, -0.02em): app page H1 via `PageHeader`.
- **Title** (500, 1.125rem, 1.75rem line): site H3s, list item titles.
- **Card title** (500, 1rem, 1.5rem line): app card headings, empty-state headings.
- **Body (site)** (400, 15px, 1.5–1.75rem line, muted): section copy, max-width 24–42rem. Hero lede is 1.125rem/1.75rem.
- **Body (app)** (400, 0.875rem, 1.25rem line): table cells, descriptions.
- **Label** (400 or 500, 0.75rem, 1rem line): badges, filter labels, meta. Sentence case, no tracking.
- **Data** (400, 0.75rem, Geist Mono, tabular): rule IDs, file:line locations, SHAs, counts. On the site via `.site-data`.
- **Metric** (500, 2.25rem, -0.02em, tabular): the single open-findings count on the dashboard.

### Named Rules
**The Two Weights Rule.** Shipped type uses 400 and 500 only. 600 is loaded but no element uses it; reserve it for a genuine exception.

**The Data Voice Rule.** Mono is for machine strings and numbers: SHAs, paths, rule IDs, counts. Never for prose, headings or labels.

**The Sentence Case Rule.** No uppercase, no tracked-out labels, anywhere in the build.

## Layout

- **Container:** `max-w-7xl` (80rem), centred, gutters 16px → 24px at `sm`.
- **Site:** 12-column grid at `lg`. Section rhythm 96px vertical (`py-24`), 112–128px at `lg`, the close up to 160px. Sections are separated by full-width 1px borders, not cards. Common splits: heading 4–5 cols / body 7–8 cols; page hero 9 cols with a 3-col parallax rail. Header 64px, sticky, paper ground with bottom border.
- **App:** sidebar (collapsible to icons) plus content at `max-w-7xl`. Grid gap 24px. `PageHeader` sits 24px above content.
- **Dashboard (recorded decision D-30):** reading order is Configuration, System health, Repositories, Open findings. Row one is two equal columns; row two is `1fr / 2fr`, so open findings get the wide column. Hierarchy comes from width, not from reordering, size or colour.
- **Cards:** internal spacing 16px (12px for `size="sm"`), applied as both gap and padding.
- **Filters:** a bordered panel, 16px padding, a three-field row (repository 14rem, scanner 12rem, rule ID fluid), then a hairline and toggle groups.
- **Responsive:** single column below `lg` for both dashboard rows; the site's horizontal scroll becomes a 2-column wrap below 1024px.

## Elevation & Depth

Flat. Depth is a tone step (Paper → Sheet → Ink 100; in dark, ground → card → popover → surface) plus a 1px hairline or a 1px `foreground/10` ring on cards. No in-page shadows exist in the app or site components.

### Shadow Vocabulary
- **Floating overlay** (`shadow-md` / `shadow-lg`, Tailwind defaults): dropdown menus, select popups and the sheet only, inherited from the shadcn/Base UI primitives. These detach from the page and are the only shadows in the build.

### Named Rules
**The Surface Step Rule.** A container is lifted by a lighter (or in dark, lighter-graphite) surface and a hairline, never by a shadow. Shadows belong only to layers that float over the page.

## Shapes

- **Radius scale** from `--radius: 0.625rem`: 6px (sm), 8px (md), 10px (lg), 14px (xl). Buttons and the site CTA are 10px, the site header button 8px, badges and empty states 8px, cards and site panels 14px.
- **Full round** for graph nodes, severity dots, the sidebar active rail, the severity distribution bar and the close section's ring.
- **Graph geometry is the signature form:** a straight main line, a fix branch that leaves on a cubic curve, solid nodes for what happened, hollow rings for what did not run, and a larger hollow ring for the merge that waits. Strokes are 2px in the brand mark, 3–3.5px in illustrations, 18px in the close ring.
- **Dashed border** marks an empty state (`border-dashed`, 8px radius).

## Components

### Buttons
Quiet and solid; one ink action per view.
- **Shape:** 10px radius; height 32px (default), 28px (sm), 24px (xs), 36px (lg).
- **Primary:** Ink fill, Paper text, weight 500, 14px. Hover drops to 80% fill. Press nudges down 1px.
- **Outline:** Paper fill, hairline border, hover to the muted wash.
- **Ghost / Link / Secondary:** muted-wash hover; link underlines with a 4px offset.
- **Destructive:** a 10% red wash with red text, never a solid red block.
- **Focus:** 3px ring at `ring/50` plus ring-coloured border.
- **Site CTA ("Get started"):** 48px tall, 20px padding, 15px/500, Ink fill, hover to Ink 800, press scales to 0.98, trailing arrow nudges 2px right on hover; 200ms with the site ease-out. The secondary site action is a text link with an Ink 300 underline that darkens to Ink on hover.

### Status badge
Always an icon plus text. 12px/400, 2px × 6px padding, 8px radius, a 9% `color-mix` wash of the tone behind tone-coloured text, 12px Lucide icon.
- **ok:** circle-check, green: passed, completed, fixed, live, ready. **done:** circle-check, Ink on a muted surface: set up and in place (Configured, Connected, Customized, Push scans: on), so green keeps meaning "passed". **progress:** loader-circle, graphite on muted, spins only under `motion-safe`: Running, Pending. **warning:** triangle-alert, amber. **error:** circle-x, red. **neutral:** circle-dashed, graphite.
- Finding statuses map onto it: Open → error, Reopened → warning, Fixed → ok, Removed and Ignored → neutral. Verdicts map PASSED → ok "Passed", FAILED → error "Failed", NOT_APPLICABLE → neutral "Not applicable"; the site's `VerdictChip` reuses this component so both scopes speak one language.

### Severity badge
Always a dot plus text. 8px round dot in the severity colour, 6px gap, 12px/500 label in the same colour: Critical, High, Medium, Low, Info. No fill, no border.

### Filter toggles
Severity and status filters are `aria-pressed` buttons in labelled groups. Unpressed is the outline button, pressed is the primary (Ink) button; 28px tall, 12px text. Severity toggles carry a 6px severity dot before the label, so the pressed Ink state never hides which severity it is. A ghost "Clear filters" sits at the row end.

### Cards / Containers
- **Corner:** 14px. **Background:** Sheet (night-card in dark). **Border:** 1px ring at foreground/10. **Shadow:** none.
- **Padding:** 16px (12px small). Footer gets a hairline top and a 50% muted wash.
- **Header:** a 16px muted Lucide icon beside a 16px/500 H2.

### Tables
Full-width, 14px. Head cells 40px tall, weight 500, foreground (not muted). Rows separated by hairlines, hover to a 50% muted wash. Cells mix a 14px/500 primary line with a 12px mono secondary line (rule name over rule ID); locations are mono and truncate with a `title`.

### Navigation
- **App sidebar:** Sidebar Paper ground, collapsible to an icon rail. Brand mark plus product name at the top. The active item shows a 2px × 16px rounded Ink rail on its left edge that fades in; counts sit right-aligned in 12px muted text.
- **Site header:** sticky, 64px, Paper with a bottom hairline. Links 14px muted, hover to foreground; a compact Ink button (36px, 8px radius).

### Brand mark
A 24-unit SVG in `currentColor`: a vertical main line, a fix branch that curves out and back, and a hollow node on the branch filled with the page background. 2px round-capped strokes, rendered at 20px. It is the graph in miniature.

### Commit graph (signature)
The site hero is a three.js scene in the same palette (ink rails, Ink 300 rails in depth, red finding, green passed, Ink 400 hollow for not-run, a hollow Ink merge ring). Scroll draws the fix branch commit by commit while the hero is pinned. Under reduced motion or without WebGL, `GraphFallback` renders the final state as a static SVG with an accessible label.

### Log ticker and marquees
A 48px strip at the fold of state-dotted log lines; a "where it fits" strip below. Both use the `Marquee` primitive with masked edges.

### Motion and reduced motion

Site only, all in `src/components/site/motion/` and `site-tokens.css`. The app animates only component state (colour transitions, the sidebar rail fade).

- **Easing:** one family. `--site-ease-out` `cubic-bezier(0.23, 1, 0.32, 1)` and `--site-ease-in-out` `cubic-bezier(0.77, 0, 0.175, 1)`. Hovers 200ms.
- **Load entrance:** `.site-enter`, 700ms fade plus 12px rise, staggered 0 / 90 / 180ms on hero H1, lede and actions. Its end state is its resting state, so content is visible without animation.
- **Scroll-scrubbed:** the hero graph (pinned, drawn by scroll); `HorizontalScroll` pins a section at `lg` and turns vertical scroll into a sideways pass with a 1px progress hairline (scrub 0.5); the product walkthrough (`ProductDemo`) pins its shell at `lg` below the header and maps scroll progress to its nine stages (0.6 viewport per stage, then a 0.9 viewport hold on the final stage before it releases), with stage pills, file and finding clicks and Accept scrolling to the stage they need; `Parallax` moves section rails and headings against scroll (speeds from 36 to 60 px and -60 to -90 px; the close section's merge ring is a 3px hairline ring at -60).
- **Velocity-coupled marquee:** a base drift (36–52 px/s) plus decayed scroll velocity; pauses on hover and focus; off-screen it stops.
- **Smooth scroll:** Lenis (lerp 0.11) on GSAP's ticker, site only.
- **The one loop:** `.site-pulse-dot` (1.8s opacity pulse) marks live status inside product mocks.

#### Reduced motion
- Lenis is not created; native scrolling.
- The hero renders `GraphFallback` (static SVG); no WebGL canvas is created.
- `.site-enter` and `.site-pulse-dot` animations are removed; `Parallax` does nothing; `HorizontalScroll` stays an ordinary wrapping grid; `ProductDemo` is not pinned and is stepped with its stage pills and Back / Next (it never advances on a timer); `Marquee` becomes a native horizontally scrollable row.
- App-wide: all animation and transition durations collapse to 0.01ms and spinners stop.

#### Named Rules
**The Scroll Owns Motion Rule.** On the site, motion is either scrubbed by scroll or a single load entrance. Nothing loops except a live-status dot.

## Do's and Don'ts

### Do:
- **Do** keep Ink as the only emphasis colour; one Ink action per view.
- **Do** render status as icon + text (`StatusBadge`) and severity as dot + text (`SeverityBadge`). Reuse them; don't restyle per page.
- **Do** lift containers with a surface step and a hairline (Sheet on Paper, 1px foreground/10 ring).
- **Do** set mono only on SHAs, paths, rule IDs and counts, with tabular numerals.
- **Do** keep the dashboard order Configuration, System health, Repositories, Open findings, with findings in the wide `2fr` column (D-30).
- **Do** give every motion a static resting state that is the final state, and gate every scroll effect on `prefers-reduced-motion: no-preference`.
- **Do** draw new illustrations from the graph vocabulary: main line, curved branch, solid node for done, hollow ring for not-run or waiting.
- **Do** choose dark-mode values from the night ramp in `globals.css`, lifting state colours for contrast as the existing ones do.

### Don't:
- **Don't** use colour for brand, emphasis, links or decoration. A hue always means a state.
- **Don't** convey severity or status by colour alone.
- **Don't** add shadows to in-page surfaces; shadows are for floating overlays only.
- **Don't** use weight 600 or bold for ordinary headings, uppercase labels or letter-spaced eyebrows.
- **Don't** use gradients or glass; the only gradient in the build is the marquee's edge mask.
- **Don't** set prose or headings in Geist Mono.
- **Don't** add looping or time-driven motion to the site beyond the live-status dot.
- **Don't** set Ink 400 (`#8a8985`) as small text on Paper: it measures 3.35:1, below AA. (Info severity was moved to Ink 500 for this reason.)

## Timestamps

Absolute times go through `formatTimestamp` (`src/lib/relative-time.ts`): medium date and short time in the viewer's locale, set in the proportional face without `tabular-nums` (tabular punctuation spaces out commas and colons in Schibsted Grotesk). Relative times ("6 days ago") follow in parentheses.
