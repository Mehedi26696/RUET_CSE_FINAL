"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { api, User } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Brand } from "@/components/brand";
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
          "Account created. An administrator will review it.",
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
        <div className="login-box">
          <Brand />
          <h1>{signup ? "Request access" : "Sign in"}</h1>
          <form onSubmit={submit}>
            <label>
              Email
              <input
                type="email"
                name="email"
                autoComplete="username"
                required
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
                  ? "Request access"
                  : "Sign in"}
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
        </div>
    </main>
  );
}
