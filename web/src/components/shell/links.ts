import {
  BookOpenText,
  Bot,
  BriefcaseBusiness,
  CalendarDays,
  ClipboardCheck,
  Compass,
  FileStack,
  FileText,
  GalleryVerticalEnd,
  History,
  Kanban,
  LibraryBig,
  MessagesSquare,
  Mic,
  Network,
  RotateCcw,
  Scale,
  Settings2,
  UserRound,
  type LucideIcon,
} from "lucide-react";

type Item = readonly [name: string, href: string, icon: LucideIcon, aliases?: string];
export const groups: { title: string; items: Item[] }[] = [
  {
    title: "工作台",
    items: [
      ["总览罗盘", "/dashboard", Compass, "工作台 首页 图谱 知识点 考点"],
      ["面试日程", "/schedule", CalendarDays, "日历 安排 提醒"],
    ],
  },
  {
    title: "求职管理",
    items: [
      ["我的简历", "/resumes", FileText, "导入简历 主简历 CV"],
      ["简历模板", "/templates", GalleryVerticalEnd],
      ["职位收藏", "/jobs", BriefcaseBusiness, "岗位收藏 收集岗位 JD"],
      ["投递看板", "/board", Kanban, "投递进度 求职进度"],
      ["Offer 对比", "/offers", Scale],
    ],
  },
  {
    title: "面试准备",
    items: [
      ["模拟面试", "/interviews", MessagesSquare],
      ["面试题库", "/question-bank", BookOpenText],
      ["录音复盘", "/reviews", FileStack],
      ["资料库", "/library", LibraryBig, "知识库 文档 上传资料"],
      ["求职助手", "/chat", Bot, "聊天 对话"],
    ],
  },
];
export const account: Item[] = [
  ["个人资料与目标", "/settings?tab=profile", UserRound, "个人设置 账号设置"],
  ["AI 模型配置中心", "/settings?tab=models", Settings2],
  ["语音引擎设置", "/settings?tab=speech", Mic],
  ["记忆来源与审计", "/settings?tab=memory", Network],
  ["问题清单追踪", "/settings?tab=issues", ClipboardCheck],
];
export const shortcuts: Item[] = [
  ...groups.flatMap((g) => g.items),
  ["新建简历", "/resumes/new", FileText],
  ["上传面试录音", "/reviews/upload", Mic],
  ["复习计划", "/interviews?tab=review", CalendarDays],
  ["错题二刷", "/interviews?tab=mistakes", RotateCcw, "错题本"],
  ["面试记录", "/interviews?tab=history", History, "面试历史 面试报告"],
  ...account,
];
