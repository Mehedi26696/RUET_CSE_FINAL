import { Dashboard } from "@/components/dashboard";
export default function AdminLayout({ children }: { children: React.ReactNode }) {
  return <Dashboard admin>{children}</Dashboard>;
}
