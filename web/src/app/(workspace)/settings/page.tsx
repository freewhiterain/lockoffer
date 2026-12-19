"use client";

import { Suspense, useState, type FormEvent } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { AudioLines, BookOpenCheck, BrainCircuit, CircleUserRound, Database, Mail } from "lucide-react";
import { Loading, Notice } from "@/components/kit";
import { save, useAction, useResource } from "@/components/career/workflow";
import { loadAuthSession, saveAuthSession, type AuthUser } from "@/lib/auth";
import { ROLE_OPTIONS, LEVEL_OPTIONS } from "@/lib/format";
import Models from "@/components/settings/Models";
import Speech from "@/components/settings/Speech";
import { Issues, Sources } from "@/components/settings/Memory";
import s from "@/components/settings/settings.module.css";

function Profile() {
  const profile = useResource<AuthUser>("/auth/me");
  const [saved, setSaved] = useState<AuthUser>();
  const [success, setSuccess] = useState(false);
  const task = useAction();
  const person = saved ?? profile.data;
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const name = String(fields.get("name")).trim();
    const role = String(fields.get("target_role")).trim();
    void task.run(async () => {
      if (!name) throw new Error("请填写你的称呼");
      const updated = await save<AuthUser>("/auth/me", "PATCH", {
        name,
        target_role: role || null,
        target_level: fields.get("target_level") ?? undefined,
      });
      const auth = loadAuthSession();
      if (auth && auth.user.id === updated.id) {
        saveAuthSession({ ...auth, user: updated });
        window.dispatchEvent(new Event("lockoffer:profile"));
      }
      setSaved(updated);
      setSuccess(true);
    });
  }
  if (profile.error) return <Notice retry={profile.reload}>{profile.error}</Notice>;
  if (!person) return <Loading />;
  const level = person.target_level || "junior";
  return (
    <div className={s.profile}>
      <aside>
        <span className={s.avatar} aria-hidden>
          {Array.from(person.name ?? "")[0] || "L"}
        </span>
        <h2>{person.name}</h2>
        <p className="muted">
          <Mail size={14} />
          {person.email}
        </p>
      </aside>
      <form
        className="panel stack"
        onSubmit={submit}
        onChange={() => {
          task.clear();
          setSuccess(false);
        }}
        key={JSON.stringify([person.name, person.target_role, person.target_level])}
      >
        <h2>个人资料</h2>
        <fieldset disabled={task.busy} className="stack">
          <label className="field">
            称呼
            <input
              name="name"
              type="text"
              required
              maxLength={80}
              defaultValue={person.name}
              autoComplete="name"
            />
          </label>
          <label className="field">
            目标岗位
            <input
              name="target_role"
              list="role-options"
              maxLength={80}
              defaultValue={person.target_role ?? ""}
              placeholder="例如 后端工程师"
            />
            <datalist id="role-options">
              {ROLE_OPTIONS.map((role) => (
                <option value={role.label} key={role.value} />
              ))}
            </datalist>
          </label>
          <label className="field">
            求职阶段
            <select name="target_level" defaultValue={level} aria-describedby="level-help">
              {!LEVEL_OPTIONS.some((option) => option.value === level) && (
                <option value={level}>{level}</option>
              )}
              {LEVEL_OPTIONS.map((item) => (
                <option key={item.value} value={item.value}>
                  {item.label}
                </option>
              ))}
            </select>
          </label>
          <small id="level-help" className="muted">
            作答记录充足后，自动模式会调整薄弱考点的复练难度。关联实习或校招岗位时，按基础难度出题。
          </small>
        </fieldset>
        {task.error && <Notice>{task.error}</Notice>}
        <div className={s.footer}>
          {success && (
            <span role="status" className={s.feedback}>
              资料已保存
            </span>
          )}
          <button className="button" disabled={task.busy}>
            {task.busy ? "保存中…" : "保存资料"}
          </button>
        </div>
      </form>
    </div>
  );
}

const sections = [
  { id: "profile", label: "个人资料", icon: CircleUserRound, view: Profile },
  { id: "models", label: "模型配置", icon: BrainCircuit, view: Models },
  { id: "speech", label: "语音引擎", icon: AudioLines, view: Speech },
  { id: "memory", label: "记忆来源", icon: Database, view: Sources },
  { id: "issues", label: "待改进项", icon: BookOpenCheck, view: Issues },
];

function Preferences() {
  const id = useSearchParams().get("tab");
  const active = sections.find((section) => section.id === id) ?? sections[0];
  const View = active.view;
  return (
    <div className={"page " + s.root}>
      <h1>设置</h1>
      <nav className={s.nav} aria-label="设置分区">
        {sections.map(({ id, label, icon: Icon }) => (
          <Link
            key={id}
            href={"/settings?tab=" + id}
            scroll={false}
            aria-current={active.id === id ? "page" : undefined}
          >
            <Icon size={17} />
            {label}
          </Link>
        ))}
      </nav>
      <View />
    </div>
  );
}

export default function SettingsPage() {
  return (
    <Suspense fallback={<Loading />}>
      <Preferences />
    </Suspense>
  );
}
