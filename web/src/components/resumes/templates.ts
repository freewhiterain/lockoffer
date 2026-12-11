import type { ResumeContent } from "@/lib/types";

export const RESUME_TEMPLATES = [
  { id: "atelier-clean", name: "匠心留白", description: "克制的墨绿层级与舒展留白，适合清晰呈现专业经历。", roles: ["技术研发", "产品运营", "金融法务"], category: "技术研发" },
  { id: "swiss-editorial", name: "瑞士编辑", description: "日期轨道与精确网格，让经历脉络一目了然。", roles: ["产品运营", "金融法务", "学术通用"], category: "产品运营" },
  { id: "pine-banner", name: "松影序章", description: "深松绿横幅建立鲜明识别，适合沉稳表达。", roles: ["技术研发", "产品运营"], category: "技术研发" },
  { id: "compact-tech", name: "技术速览", description: "紧凑信息密度与技能标签，突出工程能力。", roles: ["技术研发"], category: "技术研发" },
  { id: "executive-split", name: "双栏履历", description: "侧栏收纳资历与专长，主栏聚焦成果。", roles: ["金融法务", "产品运营"], category: "金融法务" },
  { id: "academic-minimal", name: "学术简章", description: "衬线标题与规范章节，适合研究及学术申请。", roles: ["学术通用", "设计创意"], category: "学术通用" },
] as const;

export type ResumeTemplateId = (typeof RESUME_TEMPLATES)[number]["id"];

export const SAMPLE_RESUME_CONTENT = {
  basics: { name: "林知远", headline: "后端研发工程师 · 平台与数据基础设施", phone: "138 0000 2468", email: "zhi.yuan.lin@example.com", city: "杭州", links: [{ label: "个人主页", url: "https://example.com" }], avatar_url: null },
  education: [{ id: "edu-1", school: "浙江大学 · 计算机科学与技术", degree: "硕士", start_date: "2021.09", end_date: "2024.06", gpa: "3.8 / 4.0", highlights: ["研究方向：分布式系统与数据库", "优秀研究生奖学金"] }],
  internships: [{ id: "intern-1", company: "澄海科技", role: "后端研发实习生", start: "2023.06", end: "2023.12", bullets: ["重构订单查询链路并引入组合索引，核心接口 P95 延迟降低 38%。", "设计基于 Redis 的幂等校验与异步补偿流程，覆盖日均 20 万笔订单。"] }],
  projects: [{ id: "project-1", name: "云原生任务调度平台", role: "核心开发", start: "2022.10", end: "2023.05", tech_stack: ["Go", "PostgreSQL", "Redis", "Kubernetes"], bullets: ["实现租约续期与故障接管机制，将异常恢复时间从分钟级缩短至 18 秒。", "搭建可观测性面板与压测基线，支撑 3,000 个并发任务稳定运行。"] }],
  skills: [{ id: "skill-1", category: "工程能力", items: "Go、Python、SQL、分布式系统" }, { id: "skill-2", category: "平台工具", items: "PostgreSQL、Redis、Kafka、Docker" }],
  awards: [{ id: "award-1", title: "全国大学生计算机系统能力大赛", date: "2022", detail: "华东赛区二等奖" }],
  section_order: ["education", "internships", "projects", "skills", "awards"],
} as unknown as ResumeContent;

export const EMPTY_RESUME_CONTENT = {
  basics: { name: "", headline: "", phone: "", email: "", city: "", links: [], avatar_url: null },
  education: [], internships: [], projects: [], skills: [], awards: [],
  section_order: ["education", "internships", "projects", "skills", "awards"],
} as unknown as ResumeContent;
