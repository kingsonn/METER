import type { Metadata } from "next";
import "./globals.css";
import { SiteHeader } from "@/components/site-header";

export const metadata: Metadata = {
  title: "METER — visual task factory for control-room dashboards",
  description:
    "Synthetic ops dashboards, questions compiled from a typed world spec, answers re-derived from pixels, and an evaluation board for frontier multimodal models.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <a className="skip" href="#main">
          Skip to content
        </a>
        <SiteHeader />
        <main id="main">{children}</main>
        <footer className="footer">
          <span>METER / VISUAL TASK FACTORY</span>
          <span>Image family: synthetic control-room dashboards</span>
          <span>Rendered with Pillow · oracle re-derivation, no OCR in the critical path</span>
        </footer>
      </body>
    </html>
  );
}
