import { identify } from "../monitoring";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api, tokens } from "../api/client";
import type { Me } from "../api/types";

interface Auth {
  me: Me | null;
  loading: boolean;
  signIn: (email: string, password: string) => Promise<Me>;
  /** Step 1 of sign up: emails a 6-digit code. Nothing exists until verifySignup. */
  register: (email: string, password: string, full_name?: string) => Promise<{ email: string; expires_in: number }>;
  verifySignup: (email: string, code: string) => Promise<Me>;
  resendSignupCode: (email: string) => Promise<void>;
  /** Google or Apple: signs in, or links or creates the account (rules on the server). */
  socialSignIn: (provider: "google" | "apple", idToken: string, fullName?: string) => Promise<Me>;
  signOut: () => void;
  refresh: () => Promise<Me | null>;
}

const Ctx = createContext<Auth | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [loading, setLoading] = useState(Boolean(tokens.access));
  const qc = useQueryClient();

  const refresh = useCallback(async () => {
    if (!tokens.access) { setMe(null); setLoading(false); return null; }
    try { const m = await api<Me>("/api/me/"); setMe(m); return m; }
    catch { tokens.clear(); setMe(null); return null; }
    finally { setLoading(false); }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);
  // Errors in Sentry carry a user id (never a name or email) so repeats from one person can be grouped.
  useEffect(() => { identify(me ? { id: me.id } : null, me?.memberships[0]?.workspace?.slug); }, [me]);

  const signIn = useCallback(async (email: string, password: string) => {
    const t = await api<{ access: string; refresh: string }>("/api/auth/token/", { method: "POST", body: { email, password }, auth: false });
    tokens.set(t.access, t.refresh);
    const m = await api<Me>("/api/me/");
    setMe(m);
    return m;
  }, []);

  const register = useCallback(async (email: string, password: string, full_name = "") => {
    return api<{ email: string; expires_in: number }>("/api/auth/register/", { method: "POST", body: { email, password, full_name }, auth: false });
  }, []);

  const verifySignup = useCallback(async (email: string, code: string) => {
    const t = await api<{ access: string; refresh: string; workspace: string }>("/api/auth/register/verify/", { method: "POST", body: { email, code }, auth: false });
    tokens.set(t.access, t.refresh);
    const m = await api<Me>("/api/me/");
    setMe(m);
    return m;
  }, []);

  const resendSignupCode = useCallback(async (email: string) => {
    await api("/api/auth/register/resend/", { method: "POST", body: { email }, auth: false });
  }, []);

  const socialSignIn = useCallback(async (provider: "google" | "apple", id_token: string, full_name = "") => {
    const t = await api<{ access: string; refresh: string }>(`/api/auth/social/${provider}/`, { method: "POST", body: { id_token, full_name }, auth: false });
    tokens.set(t.access, t.refresh);
    const m = await api<Me>("/api/me/");
    setMe(m);
    return m;
  }, []);

  const signOut = useCallback(() => { tokens.clear(); setMe(null); qc.clear(); }, [qc]);

  const value = useMemo(
    () => ({ me, loading, signIn, register, verifySignup, resendSignupCode, socialSignIn, signOut, refresh }),
    [me, loading, signIn, register, verifySignup, resendSignupCode, socialSignIn, signOut, refresh],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth() {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth outside AuthProvider");
  return v;
}

/** Where a signed-in user should land: scanner for door staff, the first workspace otherwise. */
export function homeFor(me: Me): string {
  if (me.memberships.length === 0) return me.is_platform_owner ? "/platform" : "/no-workspace";
  const admin = me.memberships.find((m) => m.role !== "door_staff");
  if (!admin) return "/scan";
  // A workspace with nothing in it yet is a first run: start the guided setup.
  if (admin.workspace.event_count === 0) return `/app/${admin.workspace.slug}/onboarding/1`;
  return `/app/${admin.workspace.slug}`;
}
