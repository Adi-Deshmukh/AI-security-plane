"use client";

import { gsap } from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import Lenis from "lenis";
import { useEffect } from "react";

gsap.registerPlugin(ScrollTrigger);

let activeLenis: Lenis | null = null;

/**
 * Scrolls the page to an absolute offset. Goes through Lenis when it is
 * running so the smooth-scroll state does not fight a native scroll; falls
 * back to the browser (instant under reduced motion).
 */
export function scrollPageTo(top: number) {
  if (activeLenis) {
    activeLenis.scrollTo(top, { duration: 0.9 });
    return;
  }
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  window.scrollTo({ top, behavior: reduce ? "auto" : "smooth" });
}

/**
 * Lenis smooth scrolling for the public site, driven from GSAP's ticker so
 * ScrollTrigger scrubs and Lenis share one frame clock. Skipped entirely under
 * prefers-reduced-motion: native scrolling stays untouched.
 */
export function SmoothScroll() {
  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

    const lenis = new Lenis({ lerp: 0.11, wheelMultiplier: 1 });
    activeLenis = lenis;
    lenis.on("scroll", ScrollTrigger.update);

    const tick = (time: number) => lenis.raf(time * 1000);
    gsap.ticker.add(tick);
    gsap.ticker.lagSmoothing(0);

    return () => {
      gsap.ticker.remove(tick);
      if (activeLenis === lenis) activeLenis = null;
      lenis.destroy();
    };
  }, []);

  return null;
}
