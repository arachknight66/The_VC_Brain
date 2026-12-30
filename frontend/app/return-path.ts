/** Keep a post-sign-in destination on this site. Anything else becomes the start page. */
export function safeRelativeReturnPath(value: string | null | undefined) {
  if (typeof value !== "string" || !value.startsWith("/") || value.startsWith("//")) return "/";
  try {
    const url = new URL(value, "https://app.local");
    if (url.origin !== "https://app.local") return "/";
    // "/.//host" normalises to "//host", which a browser reads as another site.
    if (url.pathname.startsWith("//") || url.pathname.startsWith("/api/auth/")) return "/";
    return `${url.pathname}${url.search}${url.hash}`;
  } catch {
    return "/";
  }
}
