import type { Metadata } from "next";
import localFont from "next/font/local";
import "./globals.css";
import { Providers } from "@/components/providers";

const aeonik = localFont({
  src: [
    { path: "../../fonts/aeoniktrial-light.otf", weight: "300", style: "normal" },
    { path: "../../fonts/aeoniktrial-regular.otf", weight: "400", style: "normal" },
    { path: "../../fonts/aeoniktrial-bold.otf", weight: "700", style: "normal" },
    { path: "../../fonts/aeoniktrial-lightitalic.otf", weight: "300", style: "italic" },
    { path: "../../fonts/aeoniktrial-regularitalic.otf", weight: "400", style: "italic" },
    { path: "../../fonts/aeoniktrial-bolditalic.otf", weight: "700", style: "italic" },
  ],
  variable: "--font-aeonik",
  display: "swap",
});

export const metadata: Metadata = {
  title: "GoldenHour | Investigation workspace",
  description: "Autonomous cross-bank fraud investigation and response.",
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={aeonik.variable}>
      <body><Providers>{children}</Providers></body>
    </html>
  );
}
