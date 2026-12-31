export function toggleDocument(ids: string[], id: string) {
  return ids.includes(id)
    ? ids.filter((value) => value !== id)
    : ids.length < 5
      ? [...ids, id]
      : ids;
}
export function scopeBody(ids: string[], advanced: boolean) {
  return {
    ...(ids.length ? { document_ids: ids } : {}),
    ...(advanced ? { advanced: true } : {}),
  };
}
