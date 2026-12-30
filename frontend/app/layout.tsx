import type { Metadata } from "next";
import "./style.css";
import "./exchange.css";
import "./status.css";
import "./workstation.css";
import "./global-desk.css";
import "./information.css";
import "./bulletins.css";
import "./digest-room.css";
import "./wire-timing.css";
import "./trader-room.css";

export const metadata: Metadata = {
  title: "Atlas Terminal · 市场工作台",
  description: "Binance 永续合约行情与数据质量工作台",
};
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN" data-theme="light">
      <body>{children}</body>
    </html>
  );
}
