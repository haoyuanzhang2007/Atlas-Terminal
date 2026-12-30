"use client";

import { Languages } from "lucide-react";
import { useEffect, useState } from "react";
import { followLanguage, switchLanguage, useLanguage } from "./language";

export default function LanguageSwitch() {
  const english = useLanguage() === "en";
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  useEffect(followLanguage, []);
  const title = english
    ? "切换为简体中文 · 终端、AI、简报和 Telegram"
    : "Switch to English · Terminal, AI, briefs and Telegram";
  async function toggle() {
    setBusy(true);
    setFailed(false);
    try { await switchLanguage(); }
    catch { setFailed(true); }
    finally { setBusy(false); }
  }
  return (
    <div className="language-switch">
      <button type="button" onClick={toggle} title={title} aria-label={title}
        disabled={busy} aria-busy={busy} lang={english ? "zh-CN" : "en"}>
        <Languages size={15} aria-hidden="true" />
        {english ? "中文" : "EN"}
      </button>
      {failed && <button className="language-error" role="alert" onClick={() => setFailed(false)}>
        {english ? "Could not save the language. Check your connection." : "语言未能保存，请检查服务连接后重试。"} ×
      </button>}
    </div>
  );
}
