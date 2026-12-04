/** Module hook: `/static/<path>` (how the server serves it) → `frontend/<path>`. */

import { pathToFileURL } from "node:url";
import { fileURLToPath } from "node:url";
import path from "node:path";

const FRONTEND = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

export async function resolve(specifier, context, next) {
  if (specifier.startsWith("/static/")) {
    const file = path.join(FRONTEND, specifier.slice("/static/".length));
    return next(pathToFileURL(file).href, context);
  }
  return next(specifier, context);
}
