import { useState, type FormEvent } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { ApiError } from "../../api/client";
import { homeFor, useAuth } from "../../auth/AuthProvider";
import { Button, Field, Input } from "../../components/ui";
import { AuthFrame } from "./AuthFrame";
import { SocialButtons, socialErrorText, type Provider } from "./SocialButtons";
import "./auth.css";

type Errors = { email?: string; password?: string; code?: string; other?: string };

/** Turns a DRF error body into one message per field. */
function readErrors(err: unknown): Errors {
  if (err instanceof ApiError && err.data && typeof err.data === "object" && (err.status === 400 || err.status === 429 || err.status === 503)) {
    const d = err.data as Record<string, string[] | string>;
    const first = (v: string[] | string | undefined) => (Array.isArray(v) ? v[0] : v);
    return { email: first(d.email), password: first(d.password), code: first(d.code), other: first(d.non_field_errors) ?? first(d.detail) };
  }
  return { other: "Could not reach the server. Check your connection." };
}

/**
 * Self-serve sign up in two steps. Email and password first; then the 6-digit code we
 * email, which proves the address is theirs. Only then is the account made, with a
 * workspace that has a placeholder name (the guided setup asks for the real one), or
 * with the workspaces this email was already invited to.
 */
export default function CreateAccount() {
  const { me, register, verifySignup, resendSignupCode, socialSignIn } = useAuth();
  const nav = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [sentTo, setSentTo] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [errors, setErrors] = useState<Errors>({});
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  if (me) return <Navigate to={homeFor(me)} replace />;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true); setErrors({});
    try { const r = await register(email, password); setSentTo(r.email); setCode(""); setNote(""); }
    catch (err) { setErrors(readErrors(err)); }
    finally { setBusy(false); }
  };

  const verify = async (e: FormEvent) => {
    e.preventDefault();
    if (!sentTo) return;
    setBusy(true); setErrors({}); setNote("");
    try { const m = await verifySignup(sentTo, code); nav(homeFor(m), { replace: true }); }
    catch (err) {
      const found = readErrors(err);
      // Taken while the code was on its way: back to the first step to say so.
      if (found.email) { setSentTo(null); setErrors(found); } else setErrors(found);
    } finally { setBusy(false); }
  };

  const resend = async () => {
    if (!sentTo) return;
    setErrors({}); setNote("");
    try { await resendSignupCode(sentTo); setNote(`A new code is on its way to ${sentTo}. The old one no longer works.`); setCode(""); }
    catch (err) { setErrors(readErrors(err)); }
  };

  const social = async (provider: Provider, idToken: string, fullName: string) => {
    setErrors({});
    try { const m = await socialSignIn(provider, idToken, fullName); nav(homeFor(m), { replace: true }); }
    catch (err) { setErrors({ other: socialErrorText(err, provider) }); }
  };

  if (sentTo) {
    return (
      <AuthFrame>
        <div className="stack" style={{ gap: 6 }}>
          <h1>Check your email</h1>
          <p className="muted">We sent a 6-digit code to <strong>{sentTo}</strong>. Enter it here to finish creating your account. It works for 15 minutes.</p>
        </div>
        <form onSubmit={verify}>
          <Field label="Code" error={errors.code}>
            <Input
              inputMode="numeric" autoComplete="one-time-code" pattern="[0-9 ]*" maxLength={7} placeholder="123 456"
              value={code} onChange={(e) => setCode(e.target.value.replace(/[^0-9 ]/g, ""))}
              required autoFocus invalid={!!errors.code}
              style={{ fontFamily: "var(--font-mono)", fontSize: 22, letterSpacing: 4, textAlign: "center" }}
            />
          </Field>
          {errors.other && <p style={{ color: "var(--danger-text)", fontSize: 13 }}>{errors.other}</p>}
          {note && <p className="muted" style={{ fontSize: 13 }}>{note}</p>}
          <Button type="submit" variant="primary" block loading={busy} disabled={busy || code.replace(/\D/g, "").length !== 6}>Create account</Button>
        </form>
        <div className="links">
          <button type="button" className="link-button" onClick={() => { setSentTo(null); setErrors({}); setNote(""); }}>Use a different email</button>
          <button type="button" className="link-button" onClick={resend}>Send a new code</button>
        </div>
      </AuthFrame>
    );
  }

  return (
    <AuthFrame>
      <div className="stack" style={{ gap: 6 }}>
        <h1>Create an account</h1>
        <p className="muted">You will be the admin of your own workspace. Add events, guests and door staff from there.</p>
      </div>
      <SocialButtons mode="signup" onToken={social} />
      <form onSubmit={submit}>
        <Field label="Email" error={errors.email}><Input type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} required invalid={!!errors.email} /></Field>
        <Field label="Password" hint="At least 10 characters. A short sentence you will remember works well." error={errors.password}><Input type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} required minLength={10} invalid={!!errors.password} /></Field>
        {errors.other && <p style={{ color: "var(--danger-text)", fontSize: 13 }}>{errors.other}</p>}
        <Button type="submit" variant="primary" block loading={busy}>Continue</Button>
      </form>
      <div className="links"><span className="muted">Already have one?</span><Link to="/sign-in">Sign in</Link></div>
    </AuthFrame>
  );
}
