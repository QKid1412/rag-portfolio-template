/**
 * Browser storage keys, in one place.
 *
 * Everything this app keeps in the visitor's browser lives under one neutral
 * prefix: the theme they picked, their signed progress token, their chat
 * transcript, and the random id their browser made for itself. Nothing
 * secret is ever stored — no admin key, no API key, no provider setting.
 */

const PREFIX = "portfolio.";

/**
 * Keys written by earlier versions, which used a product name as the prefix.
 * Moved across once so a returning visitor keeps their progress and their
 * conversation; the old keys are then removed.
 */
const LEGACY_PREFIX = "atlas.";
const NAMES = ["theme", "progress", "conversation", "visitor"];

export function storageKey(name) {
  return PREFIX + name;
}

function migrateLegacyKeys() {
  try {
    for (const name of NAMES) {
      const legacy = localStorage.getItem(LEGACY_PREFIX + name);
      if (legacy === null) continue;
      if (localStorage.getItem(PREFIX + name) === null) {
        localStorage.setItem(PREFIX + name, legacy);
      }
      localStorage.removeItem(LEGACY_PREFIX + name);
    }
  } catch {
    /* Storage unavailable — nothing to migrate. */
  }
}

migrateLegacyKeys();
