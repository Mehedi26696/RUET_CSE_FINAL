import { notFound } from "next/navigation";
import { BankManagement, Failures, ModelUsage } from "@/components/workspace/admin-pages";
import { Operations } from "@/components/workspace/operations";
import { Investigations } from "@/components/workspace/cases";
import { Investigation } from "@/components/workspace/investigation";

export default async function Page({ params }: { params: Promise<{ view: string[] }> }) {
  const { view } = await params;
  if (view[0] === "investigations" && view.length === 2) return <Investigation key={view[1]} id={view[1]} />;
  if (view.length !== 1) notFound();
  switch (view[0]) {
    case "live": return <Operations expanded />;
    case "investigations": return <Investigations />;
    case "banks": return <BankManagement />;
    case "failures": return <Failures />;
    case "usage": return <ModelUsage />;
    default: notFound();
  }
}
