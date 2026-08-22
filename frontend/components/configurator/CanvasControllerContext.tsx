"use client";

import { createContext, useContext, useRef, type MutableRefObject, type ReactNode } from "react";

import type { CanvasController } from "../../lib/canvas/controller";

// Shares the imperative `CanvasController` (SPEC §5.3) from StoleCanvas up to the sibling toolbar
// components. A ref rather than reactive state: the controller is an imperative handle (it closes
// over the Fabric instance), so nothing re-renders when it is (un)registered — consumers call its
// methods from event handlers only (Rule 6). StoleCanvas remounts per stole, re-registering a fresh
// controller each time.
type ControllerRef = MutableRefObject<CanvasController | null>;

const CanvasControllerContext = createContext<ControllerRef | null>(null);

export function CanvasControllerProvider({ children }: { children: ReactNode }) {
  const ref = useRef<CanvasController | null>(null);
  return (
    <CanvasControllerContext.Provider value={ref}>{children}</CanvasControllerContext.Provider>
  );
}

// The shared controller ref. `.current` is null until StoleCanvas mounts; callers guard with `?.`.
export function useCanvasController(): ControllerRef {
  const ref = useContext(CanvasControllerContext);
  if (ref === null) {
    throw new Error("useCanvasController must be used within a CanvasControllerProvider");
  }
  return ref;
}
