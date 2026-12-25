import { createContext, useContext } from "react";
import type { Loaded } from "./hooks";
import type { Cohort, Health } from "./types";

/** What every view needs to know about the service and the cohort on the desk. */
export interface Session { health: Health | null; cohorts: Loaded<Cohort[]>; cohort: Cohort | null }
export const SessionContext = createContext<Session>({ health: null, cohorts: { data: null, error: null, reload: () => undefined }, cohort: null });
export const useSession = () => useContext(SessionContext);

/** Reviews, replies, uploads and live runs need a server, and a recorded cohort takes no more changes. */
export const isRecorded = (c: Cohort | null | undefined) => !!c?.recorded_at;

const GUIDE = "understory.guide";
const store = () => { try { return sessionStorage; } catch { return null; } };
export const guideOff = () => store()?.getItem(GUIDE) === "off";
export const endGuide = () => store()?.setItem(GUIDE, "off");
