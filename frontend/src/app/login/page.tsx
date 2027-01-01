"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { ArrowRight, ShieldCheck, Network, Clock3 } from "lucide-react";
import { api, User } from "@/lib/api";
import { Button } from "@/components/ui/button";
export default function Login() {
  const router = useRouter();
  const [signup, setSignup] = useState(false),
    [busy, setBusy] = useState(false),
    [message, setMessage] = useState("");
  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setMessage("");
    const data = new FormData(event.currentTarget);
    try {
      const body = {
        email: data.get("email"),
        password: data.get("password"),
        ...(signup ? { bank: data.get("bank") } : {}),
      };
      if (signup) {
        await api("auth/signup", "POST", body);
        setSignup(false);
        setMessage(
          "Account created. An administrator will review your bank access.",
        );
      } else {
        const result = await api<{ user: User }>("auth/login", "POST", body);
        router.push(result.user.role === "ADMIN" ? "/admin" : "/portal");
      }
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Unable to sign in");
    } finally {
      setBusy(false);
    }
  }
  return (
    <main className="login">
      <section className="login-story">
        <a className="brand" href="/login">
          <span className="brand-icon">
            <Clock3 size={23} />
          </span>
          golden<span>hour</span>
        </a>
        <div className="login-copy">
          <span className="eyebrow">EVERY MINUTE MATTERS</span>
          <h1>
            Follow the money.
            <br />
            <em>Protect what matters.</em>
          </h1>
          <p>
            One investigation workspace. Five banks.
            <br />
            Autonomous response in the moments that count.
          </p>
          <div className="login-features">
            <span>
              <Network size={18} /> Cross-bank intelligence
            </span>
            <span>
              <ShieldCheck size={18} /> Evidence-led decisions
            </span>
          </div>
        </div>
        <footer>
          BYTE CITY · GOLDEN HOUR MISSION <span>RUET CSE FEST 2K27</span>
        </footer>
      </section>
      <section className="login-form">
        <div className="login-box">
          <span className="eyebrow">SECURE WORKSPACE</span>
          <h2>{signup ? "Join your bank’s team" : "Welcome back"}</h2>
          <p className="muted">
            {signup
              ? "Create an officer account for administrator review."
              : "Sign in to your fraud response workspace."}
          </p>
          <form onSubmit={submit}>
            <label>
              Work email
              <input
                type="email"
                name="email"
                autoComplete="username"
                required
                placeholder="you@bank.com"
              />
            </label>
            <label>
              Password
              <input
                type="password"
                name="password"
                autoComplete={signup ? "new-password" : "current-password"}
                minLength={signup ? 12 : 1}
                required
                placeholder="Enter your password"
              />
            </label>
            {signup && (
              <label>
                Bank
                <select name="bank">
                  {["BCB", "DOEL", "NEON", "OHB", "SKY"].map((b) => (
                    <option key={b}>{b}</option>
                  ))}
                </select>
              </label>
            )}
            <Button disabled={busy} className="full">
              {busy
                ? "Please wait…"
                : signup
                  ? "Request officer access"
                  : "Sign in"}
              <ArrowRight size={17} />
            </Button>
          </form>
          {message && (
            <p className="notice-message" role="status">
              {message}
            </p>
          )}
          <p className="signup-link">
            {signup ? "Already have access?" : "New bank officer?"}{" "}
            <button
              onClick={() => {
                setSignup(!signup);
                setMessage("");
              }}
            >
              {signup ? "Sign in" : "Request access"}
            </button>
          </p>
          <div className="login-assurance">
            <ShieldCheck size={15} /> Access is restricted to authorized bank
            teams.
          </div>
        </div>
      </section>
    </main>
  );
}
