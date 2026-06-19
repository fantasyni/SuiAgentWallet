---
name: no-logging-in-toolcallchip
description: Do not add console.log or other logging inside the ToolCallChip component
metadata:
  type: feedback
---

Do not add `console.log` (or any logging statements) inside the `ToolCallChip` component in `frontend/src/components/chat/AgentMessage.tsx`.

**Why:** User explicitly requested no logging in this component.

**How to apply:** When editing the `ToolCallChip` component (lines 1115–1179 of `AgentMessage.tsx`), never add `console.log`, `console.warn`, `console.error`, or any other logging statements.
