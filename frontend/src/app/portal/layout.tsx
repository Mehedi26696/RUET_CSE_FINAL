import { Dashboard } from "@/components/dashboard";
export default function PortalLayout({ children }: { children: React.ReactNode }) {
  return <Dashboard>{children}</Dashboard>;
}
