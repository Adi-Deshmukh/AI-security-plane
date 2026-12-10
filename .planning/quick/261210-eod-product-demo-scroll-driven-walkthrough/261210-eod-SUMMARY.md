---
quick_id: 261210-eod
status: complete
commits: [6b4c65c]
---

# 261210-eod Summary: scroll-driven product walkthrough

## Done
- Removed the autoplay timer and Replay / Play / Pause from `ProductDemo`.
- At `(min-width: 1024px) and (prefers-reduced-motion: no-preference)` the demo
  shell pins at `top+80` for 3.2 viewport heights. Scroll progress maps to the
  nine stages, and the hairline follows progress continuously. The pinned
  shell is bounded to `100svh - 6rem`, and the remediation panel scrolls to its
  newest block from stage 7.
- Stage pills, file and finding clicks and Accept call `goToStep`. When the
  demo is pinned, this scrolls to the middle of the stage's band through the
  new `scrollPageTo` helper (Lenis-aware). Otherwise it sets the stage
  directly. Back / Next buttons replace the transport.
- Bug found in the browser: the shell's parent is a flex column, so GSAP turned
  `pinSpacing` off by default and the capabilities section slid over the pinned
  demo. Fixed by setting `pinSpacing: true`.
- Active stage pill was white on a light grey fill (dark-theme leftover). It now
  uses foreground on background.
- DESIGN.md motion and reduced-motion notes updated.

## Verification
- tsc and eslint clean. Vitest 245/245 (new tests: no transport and no timer
  advance; Back / Next stepping).
- Playwright `site.spec.ts` + `public-to-app.spec.ts`: 5 passed, 2 skipped.
- Headless Chromium at 1440x900: wheel-scrolling walks stages 1 to 9 with the
  shell held at 80px, then releases. Scrolling back reverses. A pill click while
  pinned moves to that stage.

## Not checked
- Real trackpad feel, short laptop viewports (<800px tall), and dark mode.
