import { apiRequest } from "@/lib/api";

export function trialCall<T>(path: string, body?: unknown) {
  return apiRequest<T>("/auth/trial" + path, body ? {method:"POST",body:JSON.stringify(body)} : {});
}

export const money = (value: number) => "¥" + (value / 1000000).toLocaleString("zh-CN", {
  minimumFractionDigits: 2, maximumFractionDigits: 6,
});
