import { notFound } from "next/navigation";
import { BankNotices, FrozenFunds, Policies } from "@/components/workspace/bank-pages";
import { Investigations } from "@/components/workspace/cases";
import { Investigation } from "@/components/workspace/investigation";

export default async function Page({ params, searchParams }: {
  params: Promise<{ view: string[] }>;
  searchParams: Promise<{ doc?: string | string[] }>;
}) {
  const { view } = await params;
  if (view[0] === "investigations" && view.length === 2) return <Investigation key={view[1]} id={view[1]} />;
  if (view.length !== 1) notFound();
  switch (view[0]) {
    case "investigations": return <Investigations />;
    case "frozen-funds": return <FrozenFunds />;
    case "policies": {
      const { doc } = await searchParams;
      return <Policies documentId={typeof doc === "string" ? doc : undefined} />;
    }
    case "notices": return <BankNotices />;
    default: notFound();
  }
}
