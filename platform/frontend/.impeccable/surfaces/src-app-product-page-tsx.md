---
version: 1
slug: "src-app-product-page-tsx"
primary_target: "src/app/product/page.tsx"
related_targets: ["src/app/product/how-it-works/page.tsx","src/app/product/architecture/page.tsx","src/app/product/security-model/page.tsx"]
---

# /product marketing site

Scope: /product, /product/how-it-works, /product/architecture, /product/security-model, shared site header and footer. Visitor mode: Persuade.

Audience: technical evaluators, sceptical of AI tooling, checking whether the product is honest. Action: Get started (→ /login). Proof: the real pipeline, the product demo, honest verdicts. Constraints: neutral monochrome, colour only for state; scroll-linked 3D, parallax, continuous slider (user pins); Lenis + GSAP approved; reduced motion gets static content and no canvas.

## Direction contract

THESIS: The site is a commit graph. A finding branches off the main line, gathers proposal and verdict commits, and merges back only at the user's click. Refuses the dark-glow dev-tool hero and the split hero with a feature-card grid below.

OWN-WORLD: Off-white paper ground (#fafaf9), graphite ramp, ink (#171716) for rails, nodes and the primary button. Hairline rails, solid commit nodes, hollow ring for the waiting merge. Red only for findings and failures, green only for passed and merged, amber for medium. Schibsted Grotesk for everything set; Geist Mono only for SHAs, paths and data.

STORY: The visitor sees the graph fork at a finding, learns the model proposes and deterministic checks plus a human decide, watches the demo, then clicks Get started.

FIRST VIEWPORT: Full-bleed 3D commit graph receding from the right into depth. Headline upper-left on calm ground, subcopy, Get started (ink) and Explore the platform. Pinned for one extra viewport while scroll draws the fix branch and merges it. Example-log ticker at the fold.

FORM: Branch Graph, grounded candidate 2 of 7 (safer-register lineup, user-chosen). seed:f9139152e09be808. Signature interaction: scroll draws the fix branch commit by commit in 3D; the merge node stays hollow until the close section's Get started. Motion grammar: scroll-scrubbed only, one load entrance, parallax on section rails, a velocity-coupled marquee.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
