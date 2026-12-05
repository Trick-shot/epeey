import { useEffect, useRef, useState } from "react";
import { ApiError, api } from "../../api/client";

/**
 * "Continue with Google" and "Continue with Apple", drawn by Google's and Apple's own
 * scripts so the buttons follow their branding rules. Each gives us an ID token that the
 * server checks (apps/accounts/social.py). A provider the server has no client id for
 * shows no button, so the page works the same before the keys exist.
 */

interface SocialConfig { google_client_id: string; apple_client_id: string; apple_redirect_uri: string }
export type Provider = "google" | "apple";

interface GoogleId {
  initialize(o: { client_id: string; callback: (r: { credential: string }) => void; ux_mode?: string; context?: string; itp_support?: boolean }): void;
  renderButton(el: HTMLElement, o: Record<string, unknown>): void;
}
interface AppleSuccess { authorization: { id_token: string }; user?: { name?: { firstName?: string; lastName?: string } } }
interface AppleAuth { init(o: { clientId: string; scope: string; redirectURI: string; usePopup: boolean }): void }
declare global {
  interface Window { google?: { accounts: { id: GoogleId } }; AppleID?: { auth: AppleAuth } }
}

let config: Promise<SocialConfig> | null = null;
const loadConfig = () => (config ??= api<SocialConfig>("/api/auth/social/config/", { auth: false }).catch(() => { config = null; return { google_client_id: "", apple_client_id: "", apple_redirect_uri: "" }; }));

const scripts = new Map<string, Promise<void>>();
function loadScript(src: string) {
  if (!scripts.has(src)) {
    scripts.set(src, new Promise((resolve, reject) => {
      const s = document.createElement("script");
      s.src = src; s.async = true;
      s.onload = () => resolve();
      s.onerror = () => { scripts.delete(src); reject(new Error(`Could not load ${src}`)); };
      document.head.appendChild(s);
    }));
  }
  return scripts.get(src)!;
}

/** The server's reason when it has one (e.g. "This email already has an Epeey account..."). */
export function socialErrorText(err: unknown, provider: Provider): string {
  const name = provider === "google" ? "Google" : "Apple";
  if (err instanceof ApiError && err.data && typeof err.data === "object" && "detail" in err.data) return String((err.data as { detail: unknown }).detail);
  if (err instanceof ApiError) return `${name} sign-in didn't finish. Try again.`;
  return "Could not reach the server. Check your connection.";
}

export function SocialButtons({ mode, onToken }: {
  mode: "signin" | "signup";
  /** Called with the provider's ID token; the page signs in with it and shows any error. */
  onToken: (provider: Provider, idToken: string, fullName: string) => void;
}) {
  const [cfg, setCfg] = useState<SocialConfig | null>(null);
  const googleRef = useRef<HTMLDivElement>(null);
  const onTokenRef = useRef(onToken);
  useEffect(() => { onTokenRef.current = onToken; });

  useEffect(() => { let live = true; void loadConfig().then((c) => { if (live) setCfg(c); }); return () => { live = false; }; }, []);

  useEffect(() => {
    if (!cfg?.google_client_id || !googleRef.current) return;
    const el = googleRef.current;
    loadScript("https://accounts.google.com/gsi/client").then(() => {
      const g = window.google?.accounts.id;
      if (!g) return;
      g.initialize({ client_id: cfg.google_client_id, callback: (r) => onTokenRef.current("google", r.credential, ""), context: mode === "signup" ? "signup" : "signin", itp_support: true });
      g.renderButton(el, { type: "standard", theme: "outline", size: "large", text: "continue_with", shape: "pill", logo_alignment: "center", width: Math.min(el.clientWidth || 376, 400) });
    }).catch(() => { /* blocked by the browser or offline: the email form still works */ });
  }, [cfg, mode]);

  useEffect(() => {
    if (!cfg?.apple_client_id) return;
    // Apple's script draws its button into #appleid-signin on init and reports back with
    // document events. Apple shares the name only at the first sign-in, and only here.
    const ok = (e: Event) => {
      const d = (e as CustomEvent<AppleSuccess>).detail;
      const n = d.user?.name;
      onTokenRef.current("apple", d.authorization.id_token, [n?.firstName, n?.lastName].filter(Boolean).join(" "));
    };
    document.addEventListener("AppleIDSignInOnSuccess", ok);
    loadScript("https://appleid.cdn-apple.com/appleauth/static/jsapi/appleid/1/en_US/appleid.auth.js").then(() => {
      window.AppleID?.auth.init({ clientId: cfg.apple_client_id, scope: "name email", redirectURI: cfg.apple_redirect_uri, usePopup: true });
    }).catch(() => { /* as above */ });
    return () => document.removeEventListener("AppleIDSignInOnSuccess", ok);
  }, [cfg]);

  if (!cfg || (!cfg.google_client_id && !cfg.apple_client_id)) return null;
  return (
    <div className="social">
      {cfg.google_client_id && <div className="social-google" ref={googleRef} />}
      {cfg.apple_client_id && (
        <div id="appleid-signin" className="social-apple" data-color="black" data-border="false" data-type="continue" data-border-radius="50" data-height="44" />
      )}
      <div className="social-or"><span>or {mode === "signup" ? "sign up" : "sign in"} with email</span></div>
    </div>
  );
}
