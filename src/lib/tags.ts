export function splitTags(tags: string | null | undefined): string[] {
  if (!tags) return [];
  if (typeof tags !== 'string') return [];
  return tags
    .split(/[,\n]/g)
    .map((t) => t.trim())
    .filter(Boolean);
}
