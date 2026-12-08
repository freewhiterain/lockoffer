import { describe, expect, it } from "vitest";

import {
  ResumeContentSchema,
  ResumeCreateSchema,
  reorderResumeSections,
  type ResumeContent,
} from "@/lib/resume-schema";

const validResume: ResumeContent = {
  basics: { name: "周行", headline: "后端工程师", phone: "", email: "", city: "", links: [], avatar_url: null },
  section_order: ["education", "internships", "projects", "skills", "awards"],
  education: [],
  internships: [],
  projects: [],
  skills: [],
  awards: [],
};

describe("resume schema", () => {
  it("accepts the shared resume contract and rejects malformed JSON", () => {
    expect(ResumeContentSchema.safeParse(validResume).success).toBe(true);
    expect(ResumeContentSchema.safeParse({ ...validResume, section_order: ["education"] }).success).toBe(false);
    expect(ResumeContentSchema.safeParse({ ...validResume, extra: "not allowed" }).success).toBe(false);
  });

  it("applies nested defaults when creating an empty resume draft", () => {
    const draft = ResumeCreateSchema.parse({});

    expect(draft.content_json.basics.name).toBe("");
    expect(draft.content_json.section_order).toHaveLength(5);
    expect(draft.style_config.font_family).toBe("noto-sans");
  });

  it("reorders sections without losing or duplicating an item", () => {
    expect(reorderResumeSections(validResume.section_order, "projects", "education")).toEqual([
      "projects", "education", "internships", "skills", "awards",
    ]);
    expect(reorderResumeSections(validResume.section_order, "skills", "skills")).toEqual(
      validResume.section_order,
    );
  });
});
