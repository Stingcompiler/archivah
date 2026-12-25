"use client";

import { useEffect, useState } from "react";
import { encode } from "uqr";

const DOT = 12; // large enough to print on a certificate

/** A code that a phone's camera opens. It is a picture to print, so it is black on white in the dark mode too. */
export default function QrPicture({ text, name }: { text: string; name: string }) {
  const [url, setUrl] = useState<string>();
  useEffect(() => {
    const { data, size } = encode(text, { ecc: "M", border: 4 });
    const canvas = Object.assign(document.createElement("canvas"), { width: size * DOT, height: size * DOT });
    const pen = canvas.getContext("2d")!;
    pen.fillStyle = "white";
    pen.fillRect(0, 0, canvas.width, canvas.height);
    pen.fillStyle = "black";
    data.forEach((row, y) => row.forEach((dark, x) => { if (dark) pen.fillRect(x * DOT, y * DOT, DOT, DOT); }));
    setUrl(canvas.toDataURL("image/png"));
  }, [text]);
  return url && (
    <div className="flex flex-col items-start gap-2">
      <img src={url} alt="رمز QR لرابط التحقق" className="w-1/2 rounded-md border border-line" />
      <a href={url} download={`${name}.png`} className="inline-flex min-h-touch items-center font-semibold text-link underline">تنزيل صورة الرمز</a>
    </div>
  );
}
