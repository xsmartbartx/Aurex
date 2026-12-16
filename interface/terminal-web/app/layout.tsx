import type { Metadata, Viewport } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import { NexoraHead } from "@/components/nexora-chrome";
import "./globals.css";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: { default: "AUREX — financial intelligence terminal", template: "%s · AUREX" },
  description:
    "Market data, research, portfolio risk and quantitative tools in one terminal. " +
    "Every number shows its source, age and license. Every AI answer can be checked.",
};

export const viewport: Viewport = { themeColor: "#0b0e14", colorScheme: "dark" };

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}>
      <head>
        <NexoraHead />
      </head>
      <body className="h-full">{children}</body>
    </html>
  );
}
