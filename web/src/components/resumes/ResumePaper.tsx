import React, { type CSSProperties, type ReactNode } from "react";
import type { ResumeStyleConfig } from "@/lib/types";
import {
  defaults,
  order,
  sections,
  type Bullet,
  type DocumentContent,
  type Entries,
  type Section,
} from "./templates";
import css from "./paper.module.css";

// Imported drafts may omit sections and store outcomes as plain strings.
type PaperExperience<T> = Omit<Partial<T>, "bullets"> & {
  bullets?: (Bullet | string)[];
};
type PaperContent = Partial<
  Pick<DocumentContent, "section_order" | "education" | "awards" | "skills">
> & {
  basics?: Partial<DocumentContent["basics"]>;
  projects?: PaperExperience<Entries["projects"]>[];
  internships?: PaperExperience<Entries["internships"]>[];
};

export type PaperProps = {
  content: PaperContent;
  paperId?: string;
  templateId?: string;
  styleConfig?: Partial<ResumeStyleConfig>;
  selectedBulletPath?: string;
  onSelectBullet?: (path: string, text: string) => void;
};

function Entry({
  time,
  title,
  children,
}: {
  time: string;
  title: string;
  children?: ReactNode;
}) {
  return (
    <div className={css.entry}>
      {time && <time>{time}</time>}
      <div className={css.details}>
        <strong>{title}</strong>
        {children}
      </div>
    </div>
  );
}

function join(...items: (string | undefined)[]) {
  return items.filter(Boolean).join(" · ");
}

export default function ResumePaper({
  content,
  paperId = "resume-paper",
  templateId = "atelier-clean",
  styleConfig,
  selectedBulletPath,
  onSelectBullet,
}: PaperProps) {
  const style = { ...defaults, ...styleConfig };
  const basics = content.basics ?? {};
  const contacts = [basics.phone, basics.email, basics.city].filter(Boolean);
  const header = (
    <div className={css.identity}>
      <strong>{basics.name || "姓名"}</strong>
      {basics.headline && <div>{basics.headline}</div>}
      <div className={css.contact}>
        {contacts.map((value, index) => (
          <span key={index}>{value}</span>
        ))}
        {basics.links
          ?.filter((link) => /^https?:\/\//i.test(link.url))
          .map((link, index) => (
            <a key={index} href={link.url} target="_blank" rel="noreferrer">
              {link.label || link.url}
            </a>
          ))}
      </div>
    </div>
  );

  function entries(section: Section) {
    if (section === "skills")
      return content.skills?.map((item) => (
        <div key={item.id}>
          <strong>{item.category}</strong> {item.items}
        </div>
      ));
    if (section === "awards")
      return content.awards?.map((item) => (
        <Entry key={item.id} title={item.title} time={item.date}>
          {" "}
          {item.detail}
        </Entry>
      ));
    if (section === "education")
      return content.education?.map((item) => (
        <Entry
          key={item.id}
          title={join(item.school, item.degree)}
          time={range(item)}
        >
          {item.gpa && <div>GPA {item.gpa}</div>}
          {item.highlights.map((line, index) => (
            <div key={index}>{line}</div>
          ))}
        </Entry>
      ));
    return content[section]?.map((item, index) => {
      const title =
        "company" in item
          ? join(item.company, item.role, item.city)
          : join("name" in item ? item.name : "", item.role);
      return (
        <Entry key={item.id ?? index} title={title} time={range(item)}>
          {"tech_stack" in item && item.tech_stack && (
            <div className={css.tech}>
              {item.tech_stack.map((tech, i) => (
                <span key={i}>{tech}</span>
              ))}
            </div>
          )}
          <ul>
            {item.bullets?.map((value, i) => {
              const path = `${section}.${index}.bullets.${i}`;
              const bullet =
                typeof value === "string" ? { id: path, text: value } : value;
              return (
                bullet.text && (
                  <li key={bullet.id}>
                    {onSelectBullet ? (
                      <button
                        type="button"
                        aria-pressed={selectedBulletPath === path}
                        onClick={() => onSelectBullet(path, bullet.text)}
                      >
                        {bullet.text}
                      </button>
                    ) : (
                      bullet.text
                    )}
                  </li>
                )
              );
            })}
          </ul>
        </Entry>
      );
    });
  }
  function group(section: Section) {
    if (!content[section]?.length) return null;
    return (
      <section key={section} className={css.group}>
        <h2>{sections[section]}</h2>
        {entries(section)}
      </section>
    );
  }
  const variables = {
    "--resume-gap": "16px",
    "--resume-margin": `${style.page_margin_mm}mm`,
    "--resume-font-size": `${style.font_size_pt}pt`,
    "--resume-line-height": style.line_height,
    "--accent": style.accent_color,
    fontFamily:
      style.font_family === "noto-serif"
        ? '"Noto Serif CJK SC", "Songti SC", SimSun, serif'
        : '"Noto Sans CJK SC", "PingFang SC", "Microsoft YaHei", sans-serif',
  } as CSSProperties;
  const side: Section[] = ["education", "skills"];
  const sequence = content.section_order ?? order;
  return (
    <article
      id={paperId}
      data-resume-ready="true"
      data-template={templateId}
      className={css.paper}
      style={variables}
    >
      {templateId === "executive-split" ? (
        <>
          <div>
            {header}
            {sequence.filter((part) => side.includes(part)).map(group)}
          </div>
          <div>
            {sequence.filter((part) => !side.includes(part)).map(group)}
          </div>
        </>
      ) : (
        <>
          {header}
          {sequence.map(group)}
        </>
      )}
    </article>
  );
}

function range(item: { start_date?: string; end_date?: string }) {
  return [item.start_date, item.end_date].filter(Boolean).join(" – ");
}
