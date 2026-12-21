// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import OffersPage from "@/app/(workspace)/offers/page";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const application = { id: "apply-a", company: "青山", title: "产品经理", stage: "offer" };
const weights = { compensation: 12, growth: 42, wlb: 26, team: 17, brand: 3 };
const details = {
  company: "青山",
  role: "产品经理",
  city: "杭州",
  base_monthly_k: 24.25,
  months: 14,
  sign_on_k: 0,
  equity_annual_k: 20,
  growth_score: 81,
  wlb_score: 0,
  team_score: 76,
  brand_score: 68,
  notes: "确认试用期",
};
const offer = {
  ...details,
  id: "offer-a",
  application_id: application.id,
  updated_at: "2030-10-01T12:03:07.193247Z",
  annual_cash_k: 339.5,
  first_year_total_k: 359.5,
  weighted_score: 62.3,
  rank: 1,
};
const advice = {
  recommended_company: "并列第一 · 青山 · 产品经理、白云 · 产品经理",
  recommended_offer_id: null,
  tied_offer_ids: ["offer-a", "offer-b"],
  summary: "两份 Offer 的综合分相同。",
  tradeoffs: ["比较团队风格"],
  negotiation_tips: ["询问调薪周期"],
  used_fallback: false,
};

const ok = (data: unknown) => Response.json({ data });
const click = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
const change = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });

function setup() {
  const requests: { url: string; method: string; body: unknown }[] = [];
  const api = {
    requests,
    list: () => ok({ items: [offer, { ...offer, id: "offer-b", company: "白云" }], weights }),
    board: () => ok({ columns: [{ items: [application] }] }),
    write: () => ok({}),
  };
  vi.stubGlobal("fetch", async (input: string, init: RequestInit = {}) => {
    const url = input.replace("/api/v1", "");
    const method = init.method ?? "GET";
    if (url === "/applications/board") return api.board();
    if (method === "GET" && url === "/offers") return api.list();
    requests.push({ url, method, body: JSON.parse(String(init.body)) });
    return url === "/offers/compare-ai" ? ok(advice) : api.write();
  });
  return api;
}

it("按服务端名次显示并列及跳号，未返回名次时才使用列表位置", async () => {
  const api = setup();
  api.list = () => ok({
    items: [
      offer,
      { ...offer, id: "offer-b", company: "白云" },
      { ...offer, id: "offer-c", company: "绿水", rank: 3, weighted_score: 52 },
      { ...offer, id: "offer-d", company: "蓝海", rank: undefined, weighted_score: 40 },
    ],
    weights,
  });
  render(<OffersPage />);
  await screen.findByText("综合排序");
  for (const [company, rank] of [["青山", "1"], ["白云", "1"], ["绿水", "3"], ["蓝海", "4"]]) {
    const summary = within(screen.getByText(company).closest("summary")!);
    expect(summary.getByText(rank)).toBeInTheDocument();
    expect(!!summary.queryByText("并列")).toBe(rank === "1");
  }
  click("按当前权重分析取舍");
  expect(await screen.findByRole("heading", { name: advice.recommended_company })).toBeInTheDocument();
  expect(api.requests[0].body).toEqual({ weights, priority_note: "" });
});

it("新增时选投递可填入职位，保留手填公司并发送投递 ID", async () => {
  const api = setup();
  api.list = () => ok({ items: [], weights });
  render(<OffersPage />);
  click("录入 Offer");
  await screen.findByRole("option", { name: /青山.*产品经理/ });
  change("公司", "青山科技");
  change("关联投递", application.id);
  expect(screen.getByLabelText("职位")).toHaveValue(application.title);
  change("月薪（千元）", "23");
  click("保存 Offer");
  await screen.findByText("已录入 Offer");
  expect(api.requests[0]).toMatchObject({
    url: "/offers",
    method: "POST",
    body: { company: "青山科技", role: application.title, application_id: application.id },
  });
  expect(api.requests[0].body).not.toHaveProperty("expected_updated_at");
});

it("回填金额、零分和关联投递，取消关联后只保存表单字段与原始版本", async () => {
  const api = setup();
  api.list = () => ok({ items: [offer], weights });
  render(<OffersPage />);
  await screen.findByText("综合排序");
  click("编辑 Offer");
  await screen.findByRole("option", { name: /青山.*产品经理/ });
  const form = within(screen.getByRole("dialog", { name: "编辑 Offer" }));
  expect(form.getByLabelText("关联投递")).toHaveValue(application.id);
  expect(form.getByLabelText("月薪（千元）")).toHaveValue(details.base_monthly_k);
  expect(form.getByLabelText("工作节奏")).toHaveValue(0);
  expect(form.getByLabelText("备注")).toHaveValue(details.notes);
  change("关联投递", "");
  change("城市", "上海");
  api.list = () => ok({ items: [{ ...offer, city: "上海", application_id: null }], weights });
  click("保存 Offer");
  await screen.findByText("产品经理 · 上海");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(api.requests).toEqual([{
    url: "/offers/offer-a",
    method: "PATCH",
    body: { ...details, city: "上海", application_id: null, expected_updated_at: offer.updated_at },
  }]);
});

it("看板加载失败时可编辑已有记录，保留原投递关联", async () => {
  const api = setup();
  api.list = () => ok({ items: [offer], weights });
  api.board = () => Response.json({ message: "投递暂时不可用" }, { status: 503 });
  render(<OffersPage />);
  await screen.findByText("综合排序");
  click("编辑 Offer");
  expect(await screen.findByRole("alert")).toHaveTextContent("投递暂时不可用");
  change("备注", "试用期 3 个月");
  click("保存 Offer");
  await screen.findByText("已更新 Offer");
  expect(api.requests[0].body).toMatchObject({ application_id: application.id, notes: "试用期 3 个月" });
});

it("改关联时保留 Offer 原公司与职位，保存失败可带原版本重试", async () => {
  const api = setup();
  const next = { ...application, id: "apply-b", company: "青山科技", title: "产品设计" };
  api.list = () => ok({ items: [offer], weights });
  api.board = () => ok({ columns: [{ items: [application, next] }] });
  api.write = () => Response.json({ message: "保存失败" }, { status: 503 });
  render(<OffersPage />);
  await screen.findByText("综合排序");
  click("编辑 Offer");
  await screen.findByRole("option", { name: /青山科技.*产品设计/ });
  change("关联投递", next.id);
  click("保存 Offer");
  expect(await screen.findByRole("alert")).toHaveTextContent("保存失败");
  expect(screen.getByLabelText("关联投递")).toHaveValue(next.id);
  api.write = () => ok({});
  click("保存 Offer");
  await screen.findByText("已更新 Offer");
  expect(api.requests).toHaveLength(2);
  expect(api.requests[1].body).toEqual({
    ...details,
    application_id: next.id,
    expected_updated_at: offer.updated_at,
  });
  expect(api.requests[0]).toEqual(api.requests[1]);
});

it("并发编辑冲突时保留草稿，明确放弃后看到最新记录", async () => {
  const api = setup();
  api.list = () => ok({ items: [offer], weights });
  api.write = () => Response.json({ message: "Offer 已被更新" }, { status: 409 });
  render(<OffersPage />);
  await screen.findByText("综合排序");
  click("编辑 Offer");
  change("备注", "我的修改");
  api.list = () => ok({ items: [{ ...offer, notes: "另一个窗口的修改" }], weights });
  click("保存 Offer");
  expect(await screen.findByRole("alert")).toHaveTextContent("Offer 已被更新");
  expect(screen.getByLabelText("备注")).toHaveValue("我的修改");
  click("放弃修改并查看最新记录");
  expect(await screen.findByText("另一个窗口的修改")).toBeInTheDocument();
  expect(api.requests).toHaveLength(1);
});

it("临时权重与已保存排序明确区分，调权、恢复或保存 Offer 后清除旧建议", async () => {
  const api = setup();
  render(<OffersPage />);
  await screen.findByText("综合排序");
  click("按当前权重分析取舍");
  await screen.findByText(advice.summary);
  change("成长空间权重", "90");
  expect(screen.queryByText(advice.summary)).not.toBeInTheDocument();
  click("按当前权重分析取舍");
  await screen.findByText(advice.summary);
  expect(screen.getByText(/分析使用未保存的权重/)).toBeInTheDocument();
  expect(api.requests[1].body).toMatchObject({ weights: { ...weights, growth: 90 } });
  click("恢复已保存权重");
  expect(screen.queryByText(advice.summary)).not.toBeInTheDocument();
  expect(screen.getByLabelText("成长空间权重")).toHaveValue("42");
  click("按当前权重分析取舍");
  await screen.findByText(advice.summary);
  const entry = within(screen.getByText("青山").closest("details")!);
  fireEvent.click(entry.getByRole("button", { name: "编辑 Offer" }));
  change("备注", "确认调薪");
  click("保存 Offer");
  await screen.findByText("已更新 Offer");
  expect(screen.queryByText(advice.summary)).not.toBeInTheDocument();
});
