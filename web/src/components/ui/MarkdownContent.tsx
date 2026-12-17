import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import css from "./markdown.module.css";

const plugins = [remarkGfm];
export default function MarkdownContent({ content }: { content: string }) {
  const text = content.replace(
    /\[([^[\]\r\n]{1,200})\r?\n(?:\r?\n)+([^[\]\r\n]{1,200})\]\((?=https?:\/\/)/gi,
    "[$1$2](",
  );
  return (
    <div className={css.text}>
      <Markdown
        remarkPlugins={plugins}
        components={{
          a: ({ href, children }) =>
            href && /^https?:\/\//i.test(href) ? (
              <a href={href} target="_blank" rel="noopener noreferrer">
                {children}
              </a>
            ) : (
              <span>{children}</span>
            ),
          img: ({ alt }) => (alt ? <span>{alt}</span> : null),
          table: ({ children }) => (
            <div className={css.wrap}>
              <table>{children}</table>
            </div>
          ),
        }}
      >
        {text}
      </Markdown>
    </div>
  );
}
