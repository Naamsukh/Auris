"use client";

import { useState } from "react";
import { Check, Copy, Download } from "lucide-react";
import { Button } from "@/components/ui/button";

export function CopyableBlock({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);

  function handleCopy() {
    navigator.clipboard.writeText(text).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    });
  }

  function handleDownload() {
    const blob = new Blob([text], { type: "text/plain" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "transcript.txt";
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="flex flex-col gap-2">
      <div className="flex justify-end gap-1">
        <Button size="icon-sm" variant="ghost" onClick={handleCopy}>
          {copied ? <Check /> : <Copy />}
        </Button>
        <Button size="icon-sm" variant="ghost" onClick={handleDownload}>
          <Download />
        </Button>
      </div>
      <pre className="max-h-80 overflow-y-auto rounded-md bg-muted p-3 text-xs whitespace-pre-wrap">
        {text}
      </pre>
    </div>
  );
}
