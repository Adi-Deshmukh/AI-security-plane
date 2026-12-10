---
quick_id: 261210-eod
slug: product-demo-scroll-driven-walkthrough
date: 2026-12-10
branch: feat/product-demo-scroll
---

# Quick Task 261210-eod: scroll-driven product demo

Make the /product "Walk the full path, hands on" section
(`platform/frontend/src/components/site/demo/product-demo.tsx`) advance with
the visitor's scroll instead of video-style play/pause/replay autoplay.

## Tasks

1. **Remove the autoplay transport.** Drop the interval timer, `playing`
   state, and the Replay / Play / Pause buttons.
2. **Pin and scrub on wide screens.** Under
   `(min-width: 1024px) and (prefers-reduced-motion: no-preference)` (same
   gate as `HorizontalScroll`), pin the demo shell below the 64px site header
   with GSAP ScrollTrigger and map scroll progress to the nine stages. The
   progress hairline follows progress continuously. The pinned shell is
   bounded to the viewport height; the right panel follows the newest content.
3. **Clicks move the scroll position.** Stage pills, file and finding clicks
   and "Accept fix" scroll to the stage they need (through Lenis when it is
   running). The stage then follows from the scroll position, so scrolling and
   clicking never disagree.
4. **Fallback.** Below lg or with reduced motion there is no pin. The visitor
   steps with the stage pills plus Back / Next buttons.
5. **Tests.** Update the unit tests: no Play/Pause/Replay buttons; Back/Next
   step through the stages in the fallback (jsdom has no matchMedia match).

## Acceptance

- No autoplay timer remains; nothing advances without visitor input.
- On lg+ with motion, scrolling through the section walks stages 1 to 9 and
  scrolling back reverses them.
- Pills, files, findings and Accept work in both modes.
- typecheck, lint, unit tests pass; /product e2e spec passes.
