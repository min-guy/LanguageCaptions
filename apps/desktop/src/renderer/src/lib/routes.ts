import { collectModules } from "@lla/adapters-core";
import type { ComponentType } from "react";

export interface ScreenModule { default: ComponentType; route?: { path?: string; label: string; order: number; hidden?: boolean } }
export interface ScreenRoute { name: string; path: string; label: string; order: number; hidden: boolean; Component: ComponentType }

/** File-based routing: every `screens/<name>/index.tsx` becomes a route (`/<name>`). */
export function buildRoutes(glob: Record<string, ScreenModule>): ScreenRoute[] {
  return collectModules(glob).map(({ name, module }) => ({
    name, path: module.route?.path ?? `/${name}`, label: module.route?.label ?? name, order: module.route?.order ?? 99,
    hidden: module.route?.hidden ?? false, Component: module.default,
  })).sort((a, b) => a.order - b.order || a.name.localeCompare(b.name));
}

export const screens = (): ScreenRoute[] => buildRoutes(import.meta.glob<ScreenModule>("../screens/*/index.tsx", { eager: true }));
