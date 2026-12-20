"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, apiRequest } from "@/lib/api";
import { message } from "./ResumeTools";
import { editableContent } from "./resumeValidation";
import type { DocumentRecord, Draft } from "./templates";

export function changeSet(saved: DocumentRecord, draft: Draft) {
  const keys = ["title", "template_id", "target_job_id", "content_json", "style_config"] as const;
  return Object.fromEntries(
    keys.flatMap((key) =>
      JSON.stringify(saved[key]) === JSON.stringify(draft[key]) ? [] : [[key, draft[key]]],
    ),
  );
}

export function useDocument(id: string) {
  const path = `/resumes/${id}`;
  const [document, setDocument] = useState<DocumentRecord>();
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState("");
  const [conflict, setConflict] = useState(false);
  const draft = useRef<DocumentRecord | undefined>(undefined);
  const saved = useRef<DocumentRecord | undefined>(undefined);
  const request = useRef<Promise<boolean> | null>(null);

  const replace = useCallback((data: DocumentRecord) => {
    const next = { ...data, content_json: editableContent(data.content_json) };
    saved.current = draft.current = next;
    setDocument(next);
    setDirty(false);
    setProblem("");
    setConflict(false);
  }, []);

  const reload = useCallback(
    async (signal?: AbortSignal) => {
      setProblem("");
      try {
        const data = await apiRequest<DocumentRecord>(path, { signal });
        if (!signal?.aborted) replace(data);
      } catch (e) {
        if (!signal?.aborted) setProblem(message(e));
      }
    },
    [path, replace],
  );

  useEffect(() => {
    const controller = new AbortController();
    void reload(controller.signal);
    return () => controller.abort();
  }, [reload]);

  function edit(changes: Partial<Draft>) {
    if (!draft.current) return;
    draft.current = { ...draft.current, ...changes };
    setDocument(draft.current);
    setDirty(true);
    if (!conflict) setProblem("");
  }

  const save = useCallback(async (): Promise<boolean> => {
    if (request.current) return request.current;
    setSaving(true);
    const write = async () => {
      // Acknowledging an older save must never overwrite edits made while it was in flight.
      while (draft.current && saved.current && draft.current !== saved.current) {
        const current = draft.current;
        const changes = changeSet(saved.current, current);
        if (!current.title.trim()) throw new Error("请填写简历标题。");
        if (Object.keys(changes).length === 0) {
          replace(saved.current);
          break;
        }
        const updated = await apiRequest<DocumentRecord>(path, {
          method: "PATCH",
          body: JSON.stringify({ ...changes, expected_version: saved.current.version }),
        });
        saved.current = { ...updated, pending_suggestions: current.pending_suggestions };
        if (draft.current === current) replace(saved.current);
      }
      return true;
    };
    request.current = write()
      .catch((e) => {
        setProblem(message(e));
        setConflict(e instanceof ApiError && e.status === 409);
        return false;
      })
      .finally(() => {
        request.current = null;
        setSaving(false);
      });
    return request.current;
  }, [path, replace]);

  useEffect(() => {
    if (!dirty || saving || problem || conflict || !document) return;
    const timeout = setTimeout(() => void save(), 1500);
    return () => clearTimeout(timeout);
  }, [dirty, document, problem, conflict, save, saving]);

  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = true;
    };
    const navigate = (event: MouseEvent) => {
      if (!(event.target instanceof Element)) return;
      const anchor = event.target.closest("a");
      if (
        anchor &&
        anchor.target !== "_blank" &&
        !event.metaKey &&
        !event.ctrlKey &&
        !window.confirm("仍有修改未保存，确定离开简历编辑页？")
      ) {
        event.preventDefault();
        event.stopPropagation();
      }
    };
    window.addEventListener("beforeunload", warn);
    window.document.addEventListener("click", navigate, true);
    return () => {
      window.removeEventListener("beforeunload", warn);
      window.document.removeEventListener("click", navigate, true);
    };
  }, [dirty]);

  function markConflict(error: ApiError) {
    setProblem(message(error));
    setConflict(true);
  }

  return { document, edit, dirty, problem, conflict, markConflict, saving, save, reload, replace, saved, path };
}
