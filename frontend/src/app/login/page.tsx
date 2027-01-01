"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import { ArrowRight } from "lucide-react";
import { api, type User } from "@/lib/api";
import { BANKS } from "@/lib/format";
import { Button } from "@/components/ui/button";
import { Brand, ErrorBox, Success } from "@/components/workspace/ui";

export default function Login() {
  const router = useRouter();
  const query = useQueryClient();
  const [signup, setSignup] = useState(false);
  const [busy, setBusy] = useState(false);
  const [success, setSuccess] = useState(false);
  const [error, setError] = useState<Error | null>(null);

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setSuccess(false);
    const data = new FormData(event.currentTarget);
    const body = { email: String(data.get("email")).trim(), password: data.get("password"), ...(signup ? { bank: data.get("bank") } : {}) };
    try {
      if (signup) {
        await api("auth/signup", "POST", body);
        setSignup(false);
        setSuccess(true);
      } else {
        const result = await api<{ user: User }>("auth/login", "POST", body);
        query.clear();
        query.setQueryData(["auth/me"], result.user);
        router.replace(result.user.role === "ADMIN" ? "/admin" : "/portal");
      }
    } catch (error) {
      setError(error instanceof Error ? error : new Error("Authentication could not be completed."));
    } finally {
      setBusy(false);
    }
  }

  return <main className="auth-screen"><section className="auth-shell">
    <Brand />
    <header className="auth-header"><h1>{signup ? "Request officer access" : "Sign in"}</h1>
      <p>{signup ? "Register with your bank email for administrator review." : "Access your financial crime investigation workspace."}</p></header>
    {success && <Success>Registration received. Sign in to check your approval status.</Success>}
    <ErrorBox error={error} />
    <form key={signup ? "signup" : "login"} className="auth-form" onSubmit={submit}>
      <label>Work email<input type="email" name="email" autoComplete="username" placeholder="you@bank.com" minLength={3} maxLength={254} required /></label>
      <div className="password-field">
        <label>Password<input type="password" name="password" autoComplete={signup ? "new-password" : "current-password"}
          minLength={signup ? 12 : 1} maxLength={200} required aria-describedby={signup ? "password-help" : undefined} /></label>
        {signup && <small id="password-help">Use at least 12 characters.</small>}
      </div>
      {signup && <div className="bank-field">
        <label htmlFor="signup-bank">Bank</label>
        <select id="signup-bank" name="bank" defaultValue="" required>
          <option value="" disabled>Select your bank</option>
          {BANKS.map((bank) => <option value={bank.id} key={bank.id}>{bank.name}</option>)}
        </select>
      </div>}
      <Button className="full" type="submit" disabled={busy}>{busy ? (signup ? "Submitting…" : "Signing in…") : signup ? "Request access" : "Sign in"}<ArrowRight size={16} /></Button>
    </form>
    <footer className="auth-footer"><span>{signup ? "Already registered?" : "New bank officer?"}</span>
      <button type="button" className="text-button" disabled={busy} onClick={() => { setSignup(!signup); setSuccess(false); setError(null); }}>
        {signup ? "Sign in" : "Request access"}
      </button>
    </footer>
  </section></main>;
}
