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
  Kanban,
  LibraryBig,
  MessagesSquare,
  Mic,
  Network,
  Scale,
  Settings2,
  UserRound,
  type LucideIcon,
} from "lucide-react";

type Item = readonly [string, string, LucideIcon];
export const groups: { title: string; items: Item[] }[] = [
  {
    title: "工作台",
    items: [
      ["总览罗盘", "/dashboard", Compass],
      ["面试日程", "/schedule", CalendarDays],
    ],
  },
  {
    title: "求职管理",
    items: [
      ["我的简历", "/resumes", FileText],
      ["简历模板", "/templates", GalleryVerticalEnd],
      ["职位收藏", "/jobs", BriefcaseBusiness],
      ["投递看板", "/board", Kanban],
      ["Offer 对比", "/offers", Scale],
    ],
  },
  {
    title: "面试准备",
    items: [
      ["模拟面试", "/interviews", MessagesSquare],
      ["面试题库", "/question-bank", BookOpenText],
      ["录音复盘", "/reviews", FileStack],
      ["资料库", "/library", LibraryBig],
      ["求职助手", "/chat", Bot],
    ],
  },
];
export const account: Item[] = [
  ["个人资料与目标", "/settings?tab=profile", UserRound],
  ["AI 模型配置中心", "/settings?tab=models", Settings2],
  ["语音引擎设置", "/settings?tab=speech", Mic],
  ["记忆来源与审计", "/settings?tab=memory", Network],
  ["问题清单追踪", "/settings?tab=issues", ClipboardCheck],
];
export const shortcuts: Item[] = [
  ...groups.flatMap((g) => g.items),
  ["新建简历", "/resumes/new", FileText],
  ["上传面试录音", "/reviews/upload", Mic],
  ...account,
];
