export const answerDate = (answer) => String(answer.created_at || "").slice(0, 10);
