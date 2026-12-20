import type { SseEvent } from "./api";
import type { InterviewSessionPayload } from "./types";

function record(data: unknown): data is Record<string, unknown> {
  return !!data && typeof data === "object" && !Array.isArray(data);
}

// A completed answer stream is a committed delta. If any part is ambiguous,
// let the caller load a fresh snapshot without repeating the write.
export function confirmedProgress(
  session: InterviewSessionPayload,
  answer: string,
  events: SseEvent[],
): InterviewSessionPayload | undefined {
  const current = session.turns.find((turn) => turn.id === session.current_turn_id);
  const first = events[0];
  const last = events.at(-1);
  const result = first?.data;
  const ack = last?.data;
  if (
    !current || current.status !== "active" || last?.event !== "done" ||
    !record(result) || !record(ack) || result.event !== first.event ||
    result.turn_id !== current.id || result.current_turn_id !== ack.current_turn_id ||
    result.session_complete !== ack.session_complete
  ) return;

  const followups = current.followups.slice();
  const step = followups.length;
  if (step) followups[step - 1] = { ...followups[step - 1], answer };
  const updated = {
    ...current,
    answer_text: [current.answer_text, answer].filter(Boolean).join("\n"),
    followups,
  };
  if (first.event === "followup") {
    const question = result.question_text;
    if (
      events.length !== 2 || result.current_turn_id !== current.id ||
      result.session_complete !== false || result.followup_index !== step + 1 ||
      typeof question !== "string" || !question.trim()
    ) return;
    followups.push({ question, answer: "" });
    return { ...session, turns: session.turns.map((t) => t === current ? updated : t) };
  }

  const next = session.turns.find((t) => t !== current && t.status === "active");
  const prompt = result.next_question;
  if (
    first.event !== "turn_complete" || result.current_turn_id !== (next?.id ?? null) ||
    result.session_complete !== !next || typeof result.score !== "number" ||
    !record(result.evaluation)
  ) return;
  if (next) {
    const question = events[1];
    if (
      events.length !== 3 || question.event !== "question" || !record(question.data) ||
      question.data.turn_id !== next.id || question.data.question_text !== prompt ||
      typeof prompt !== "string" || !prompt.trim() || next.followups.length
    ) return;
  } else if (events.length !== 2 || prompt !== null) return;

  updated.status = "completed";
  updated.score = result.score;
  updated.evaluation = result.evaluation;
  return {
    ...session,
    current_turn_id: next?.id ?? null,
    turns: session.turns.map((turn) => {
      if (turn === current) return updated;
      if (turn === next && typeof prompt === "string") return { ...turn, question_text: prompt };
      return turn;
    }),
  };
}
