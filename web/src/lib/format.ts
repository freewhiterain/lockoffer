export const ROLE_OPTIONS = [
  { value: "backend", label: "后端研发" },
  { value: "frontend", label: "前端研发" },
  { value: "algorithm", label: "AI Agent / 算法" },
  { value: "data", label: "数据与分析" },
  { value: "pm", label: "产品经理" },
  { value: "ops", label: "运营与增长" },
  { value: "design", label: "产品设计" },
] as const;

export const LEVEL_OPTIONS = [
  { value: "auto", label: "根据练习表现自动调整" },
  { value: "intern", label: "实习生" },
  { value: "campus", label: "校招应届" },
  { value: "junior", label: "社招初级（1-3年）" },
  { value: "senior", label: "社招高级（3年以上）" },
] as const;

export const INTERVIEW_TYPE_LABELS: Record<string, string> = {
  tech_1: "技术一面",
  tech_2: "技术二面",
  hr: "HR 面试",
  behavioral: "行为面试",
  comprehensive: "综合终面",
};

export const STAGE_OPTIONS = [
  { value: "wishlist", label: "待投递" },
  { value: "applied", label: "已投递" },
  { value: "screening", label: "筛选中" },
  { value: "written_test", label: "笔试 / 测评" },
  { value: "interview_1", label: "一面" },
  { value: "interview_2", label: "二面" },
  { value: "interview_3", label: "三面" },
  { value: "hr", label: "HR 面" },
  { value: "offer", label: "Offer" },
  { value: "rejected", label: "已淘汰" },
  { value: "archived", label: "已归档" },
] as const;

export const FOLDER_LABELS: Record<string, string> = {
  all: "全部资料",
  project: "项目文档",
  interview_exp: "面经沉淀",
  notes: "技术笔记",
  jd: "岗位 JD",
  recording: "面试录音",
};

export const TOPIC_LABELS: Record<string, string> = {
  "redis.distributed_lock": "Redis 分布式锁",
  "redis.persistence": "Redis 持久化",
  "redis.cache": "缓存穿透击穿雪崩",
  "mysql.index": "MySQL 索引与回表",
  "mysql.mvcc": "事务隔离与 MVCC",
  "kafka.idempotency": "消息幂等与顺序消费",
  "rag.retrieval": "RAG 切片与混合召回",
  "beh.tradeoff": "方案选型与取舍权衡",
  "beh.ownership": "项目个人贡献与边界",
  "beh.conflict": "冲突处理与协作",
  "sys.high_concurrency": "高并发系统设计",
  "arch.system_design": "高并发系统设计",
  "net.tcp": "TCP 握手挥手与拥塞控制",
  "os.epoll": "IO 多路复用与 epoll",
  "llm.transformer": "Transformer 与注意力机制",
};

export function topicLabel(topicKey: string, fallbackLabel?: string | null): string {
  if (fallbackLabel) return fallbackLabel;
  if (TOPIC_LABELS[topicKey]) return TOPIC_LABELS[topicKey];
  const tail = topicKey.split(".").at(-1) ?? topicKey;
  const tailLabels: Record<string, string> = {
    tradeoff: "方案权衡",
    conflict: "冲突处理",
    ownership: "项目贡献",
    idempotency: "幂等性设计",
    cache: "缓存架构",
    concurrency_models: "并发模型",
    postgresql: "PostgreSQL 内核",
    index: "索引优化",
    mvcc: "事务与 MVCC",
    retrieval: "检索召回",
    system_design: "系统设计",
  };
  return tailLabels[tail] ?? tail.replaceAll("_", " ");
}

export function normalizeRoleOption(value: string | null | undefined): string {
  const raw = (value ?? "").trim();
  if (!raw) return "backend";
  if (ROLE_OPTIONS.some((opt) => opt.value === raw)) return raw;
  if (/前端|frontend/i.test(raw)) return "frontend";
  if (/算法|agent|ai|大模型|algorithm/i.test(raw)) return "algorithm";
  if (/数据|data/i.test(raw)) return "data";
  if (/产品|pm/i.test(raw)) return "pm";
  if (/运营|增长|ops/i.test(raw)) return "ops";
  if (/设计|design|ui|ux/i.test(raw)) return "design";
  return "backend";
}

export function formatShortDate(value: string | null | undefined): string {
  if (!value) return "近期";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "近期";
  return new Intl.DateTimeFormat("zh-CN", {
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function formatClock(seconds: number): string {
  const mins = Math.floor(seconds / 60).toString().padStart(2, "0");
  const secs = (seconds % 60).toString().padStart(2, "0");
  return `${mins}:${secs}`;
}
