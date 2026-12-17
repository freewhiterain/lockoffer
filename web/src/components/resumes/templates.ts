import type { ResumeBasics, ResumeStyleConfig } from "@/lib/types";

export const RESUME_TEMPLATES = [
  {
    id: "atelier-clean",
    category: "技术研发",
    name: "匠心留白",
    description: "居中页眉与细分隔线，突出每段经历的成果。",
    roles: ["技术研发", "产品运营", "金融法务"],
  },
  {
    id: "swiss-editorial",
    category: "产品运营",
    name: "瑞士编辑",
    description: "日期独立成列，让成长轨迹更清晰。",
    roles: ["产品运营", "设计创意", "学术通用"],
  },
  {
    id: "pine-banner",
    category: "技术研发",
    name: "松影序章",
    description: "深色页眉强调姓名与求职方向。",
    roles: ["技术研发", "产品运营"],
  },
  {
    id: "compact-tech",
    category: "技术研发",
    name: "技术速览",
    description: "技术栈单独标注，给项目细节留出更多空间。",
    roles: ["技术研发"],
  },
  {
    id: "executive-split",
    category: "金融法务",
    name: "双栏履历",
    description: "侧栏收纳教育和技能，主栏展开工作与项目。",
    roles: ["金融法务", "产品运营", "设计创意"],
  },
  {
    id: "academic-minimal",
    category: "学术通用",
    name: "学术简章",
    description: "黑白衬线标题，适合研究经历和奖项。",
    roles: ["学术通用", "金融法务"],
  },
] as const;

export type ResumeTemplateId = (typeof RESUME_TEMPLATES)[number]["id"];
export const sections = {
  education: "教育背景",
  internships: "实习经历",
  projects: "项目经历",
  skills: "专业技能",
  awards: "荣誉奖项",
};
export type Section = keyof typeof sections;
export const order = Object.keys(sections) as Section[];
export const defaults: ResumeStyleConfig = {
  font_family: "noto-sans",
  font_size_pt: 10,
  line_height: 1.42,
  page_margin_mm: 14,
  accent_color: "#0F3D3E",
  smart_one_page: true,
};

// Match the editable API document. In particular, each outcome has a persistent id.
type Dated = { id: string; start_date: string; end_date: string };
export type Bullet = { id: string; text: string };
export type Experience = Dated & { role: string; bullets: Bullet[] };
export type Entries = {
  education: Dated & {
    school: string;
    degree: string;
    gpa: string;
    highlights: string[];
  };
  internships: Experience & { company: string; city: string };
  projects: Experience & { name: string; tech_stack: string[] };
  skills: { id: string; category: string; items: string };
  awards: { id: string; title: string; date: string; detail: string };
};
export type DocumentContent = {
  basics: ResumeBasics;
  section_order: Section[];
} & {
  [K in Section]: Entries[K][];
};
export type Suggestion = {
  id: string;
  section_path: string;
  original_text: string;
  suggested_text: string | null;
  reason: string;
  suggestion_type: string;
  evidence_source: { type?: string; quote?: string };
};
export type Target = { id: string; title: string; company: string };
export type Draft = {
  title: string;
  template_id: string;
  target_job_id: string | null;
  style_config: ResumeStyleConfig;
  content_json: DocumentContent;
};
export type DocumentRecord = Draft & {
  id: string;
  version: number;
  updated_at: string;
  is_primary: boolean;
  target_job?: Target | null;
  pending_suggestions_count?: number;
  pending_suggestions?: Suggestion[];
};
export type Revision = Pick<Draft, "content_json"> &
  Partial<Pick<Draft, "title" | "template_id" | "style_config">> & {
    id: string;
    version: number;
    created_at: string;
    change_summary: string;
  };

export const EMPTY_RESUME_CONTENT: DocumentContent = {
  basics: {
    name: "",
    headline: "",
    phone: "",
    email: "",
    city: "",
    links: [],
    avatar_url: null,
  },
  education: [],
  internships: [],
  projects: [],
  skills: [],
  awards: [],
  section_order: order,
};
export const SAMPLE_RESUME_CONTENT: DocumentContent = {
  basics: {
    name: "林知远",
    headline: "后端研发工程师",
    phone: "138 0000 2468",
    email: "zhi.yuan.lin@example.com",
    city: "杭州",
    links: [{ label: "个人主页", url: "https://example.com" }],
    avatar_url: null,
  },
  education: [
    {
      id: "edu-1",
      school: "浙江大学 · 计算机科学与技术",
      degree: "硕士",
      start_date: "2021.09",
      end_date: "2024.06",
      gpa: "3.8 / 4.0",
      highlights: ["研究方向为分布式系统与数据库，获优秀研究生奖学金。"],
    },
  ],
  internships: [
    {
      id: "intern-1",
      company: "澄海科技",
      role: "后端研发实习生",
      city: "杭州",
      start_date: "2023.06",
      end_date: "2023.12",
      bullets: [
        {
          id: "i1",
          text: "重构订单查询链路并引入组合索引，核心接口 P95 延迟降低 38%。",
        },
        {
          id: "i2",
          text: "设计基于 Redis 的幂等校验与异步补偿流程，覆盖日均 20 万笔订单。",
        },
      ],
    },
  ],
  projects: [
    {
      id: "project-1",
      name: "云原生任务调度平台",
      role: "核心开发",
      start_date: "2022.10",
      end_date: "2023.05",
      tech_stack: ["Go", "PostgreSQL", "Redis", "Kubernetes"],
      bullets: [
        {
          id: "p1",
          text: "实现租约续期与故障接管机制，将异常恢复时间从分钟级缩短至 18 秒。",
        },
        {
          id: "p2",
          text: "搭建可观测性面板与压测基线，支撑 3,000 个并发任务稳定运行。",
        },
      ],
    },
    {
      id: "project-2",
      name: "校园读书会",
      role: "服务端负责人",
      start_date: "2022.03",
      end_date: "2022.09",
      tech_stack: ["Python", "FastAPI", "MySQL"],
      bullets: [
        {
          id: "p3",
          text: "接入图书馆目录与借阅数据，为 13 个院系提供共享书单和阅读统计。",
        },
      ],
    },
  ],
  skills: [
    {
      id: "skill-1",
      category: "工程能力",
      items: "Go、Python、SQL、分布式系统",
    },
    {
      id: "skill-2",
      category: "平台工具",
      items: "PostgreSQL、Redis、Kafka、Docker",
    },
  ],
  awards: [
    {
      id: "award-1",
      title: "全国大学生计算机系统能力大赛",
      date: "2022",
      detail: "华东赛区二等奖",
    },
  ],
  section_order: order,
};
