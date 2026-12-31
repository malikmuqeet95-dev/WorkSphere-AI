import type { Metadata } from "next";
import { Inter, JetBrains_Mono } from "next/font/google";
import "./globals.css";
const inter = Inter({ subsets: ["latin"], variable: "--inter" });
const mono = JetBrains_Mono({ subsets: ["latin"], variable: "--jetbrains" });

export const metadata: Metadata = {
  title: "WorkSphere AI",
  description: "Enterprise AI Knowledge and Workflow Automation Platform",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className={`${inter.variable} ${mono.variable}`}>
      <body className="antialiased">{children}</body>
    </html>
  );
}
