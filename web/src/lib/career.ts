export interface JobRequirement {
  text: string;
  skill_tag: string;
  must_have: boolean;
  type: string;
}

export interface JobCard {
  id: string;
  company: string;
  title: string;
  role_category: string;
  employment_type: string;
  city: string | null;
  salary_range: string | null;
  source_url?: string | null;
  raw_text?: string;
  parsed_requirements: JobRequirement[];
}

export interface ApplicationCard extends JobCard {
  id: string;
  job_id: string;
  stage: string;
  position_order: number;
  resume_id: string | null;
  resume_title: string | null;
  resume_version: number | null;
  deadline_at: string | null;
  next_interview_at: string | null;
  notes: string | null;
}

export interface BoardColumn {
  id: string;
  title: string;
  stages: string[];
  items: ApplicationCard[];
}

export interface ApplicationBoard {
  metrics: {
    total: number;
    active: number;
    interviewed: number;
    offers: number;
    interview_rate: number;
  };
  columns: BoardColumn[];
}

const DEFAULT_COLUMN_STAGE: Record<string, string> = {
  wishlist: "wishlist",
  applied: "applied",
  written_test: "written_test",
  interview_1: "interview_1",
  interview_2_3: "interview_2",
  hr: "hr",
  offer_archived: "offer",
};

export function resolveBoardDrop(
  board: ApplicationBoard,
  activeId: string,
  overId: string,
): { target_stage: string; target_order: number } | null {
  if (activeId === overId) return null;
  const active = board.columns.flatMap((column) => column.items).find((item) => item.id === activeId);
  if (!active) return null;
  const targetItem = board.columns.flatMap((column) => column.items).find((item) => item.id === overId);
  const targetColumn = board.columns.find(
    (column) => column.id === overId || column.items.some((item) => item.id === overId),
  );
  if (!targetColumn) return null;
  const targetStage = targetItem?.stage ?? DEFAULT_COLUMN_STAGE[targetColumn.id] ?? targetColumn.stages[0];
  if (!targetStage) return null;
  const stageItems = targetColumn.items.filter((item) => item.stage === targetStage);
  const targetOrder = targetItem
    ? stageItems.findIndex((item) => item.id === targetItem.id)
    : stageItems.length;
  return { target_stage: targetStage, target_order: Math.max(0, targetOrder) };
}
