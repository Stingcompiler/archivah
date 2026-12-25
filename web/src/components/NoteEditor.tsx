"use client";

import { useState } from "react";
import type { Note } from "@/lib/db";
import { createNote, type Seen, updateNote } from "@/lib/sync";
import { Button, Dialog, Textarea } from "./ui";

const MAX = 4000; // NOTE_MAX on the server

export function NoteEditor({ note, seen, onClose }: { note?: Note; seen?: Seen; onClose: () => void }) {
  const [body, setBody] = useState(note?.body ?? "");
  const [error, setError] = useState<string>();
  const [leaving, setLeaving] = useState(false);
  const changed = body.trim() !== (note?.body ?? "");

  async function save() {
    const text = body.trim();
    if (!text) return setError("اكتب نص الملاحظة أولاً.");
    try {
      if (!note) await createNote(text);
      else if (seen && changed) await updateNote(note.id, text, seen);
      onClose();
    } catch {
      setError("لم تُحفظ على الجهاز. قد تكون المساحة ممتلئة. احذف ملفات من الجهاز ثم أعد المحاولة.");
    }
  }

  return (
    <Dialog title={note ? "تعديل الملاحظة" : "ملاحظة جديدة"} onClose={() => (changed ? setLeaving(true) : onClose())}>
      <Textarea label="النص" value={body} maxLength={MAX} error={error} autoFocus dir="auto"
        onChange={(e) => { setBody(e.target.value); setError(undefined); setLeaving(false); }} />
      {leaving && <p role="alert" className="text-danger">لم تُحفظ الملاحظة. اضغط «تجاهل» مرة أخرى للخروج دون حفظ.</p>}
      <div className="flex flex-col gap-2 lg:flex-row">
        <Button onClick={save}>حفظ</Button>
        <Button kind="secondary" onClick={() => (changed && !leaving ? setLeaving(true) : onClose())}>تجاهل</Button>
      </div>
    </Dialog>
  );
}
