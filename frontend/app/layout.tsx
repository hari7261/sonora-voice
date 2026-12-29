import "./globals.css";
import type { Metadata } from "next";
import { DM_Sans, JetBrains_Mono } from "next/font/google";
import { Providers } from "@/components/providers";

const fontSans = DM_Sans({
  subsets: ["latin"],
  variable: "--font-app-sans",
});

const fontMono = JetBrains_Mono({
  subsets: ["latin"],
  variable: "--font-app-mono",
});

export const metadata: Metadata = {
  title: {
    default: "Vāchaspati AI — Voice Platform Console",
    template: "%s | Vāchaspati AI",
  },
  description:
    "Developer workspace, voice agent builder, API credential management, billing, and control plane for Vāchaspati AI.",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html
      lang="en"
      className={`${fontSans.variable} ${fontMono.variable}`}
      suppressHydrationWarning
    >
      <body className="min-h-screen antialiased">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
