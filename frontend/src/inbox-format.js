// A notification message is "<memo title> · <what happened>" (api/memos.py notify).
export function splitNotification(message) {
  const at = (message ?? '').indexOf(' · ');
  if (at < 0) return { title: 'Credit memo', event: message ?? '' };
  return { title: message.slice(0, at).trim() || 'Untitled memo', event: message.slice(at + 3).trim() };
}
