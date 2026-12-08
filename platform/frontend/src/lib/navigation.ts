/** Thin wrapper over a hard navigation so it can be replaced in tests. */
export function hardRedirect(url: string): void {
  window.location.assign(url);
}
