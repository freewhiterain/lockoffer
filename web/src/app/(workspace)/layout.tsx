import React, { type ReactNode } from "react";

import AppShell from "@/components/shell/AppShell";

export default function WorkspaceLayout({ children }: Readonly<{ children: ReactNode }>) {
  return <AppShell>{children}</AppShell>;
}
