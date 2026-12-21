export function scheduleHref(eventId?: string | null) {
  return eventId ? "/schedule?event_id=" + encodeURIComponent(eventId) : "/schedule";
}

export function interviewWait(minutes: number) {
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  if (!hours) return rest + " 分钟";
  return hours + " 小时" + (rest ? " " + rest + " 分钟" : "");
}
