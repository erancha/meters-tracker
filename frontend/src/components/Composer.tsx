/**
 * The bottom bar of the chat: the attach button (opens the camera or photo picker), the text
 * draft, and the send button, under a notice line when one is given. Send is enabled for any
 * non-empty draft; a locked composer disables all three, and locked photos disable only the attach
 * button.
 */
import { useRef, useState } from "react";
import { texts } from "../texts";
import { Icon } from "./Icon";

export function Composer({
  onSend, onPhotos, locked = false, photosLocked = false, notice = null,
}: {
  onSend: (text: string) => void;
  onPhotos: (files: File[]) => void;
  locked?: boolean;
  photosLocked?: boolean;
  notice?: string | null;
}) {
  const [draft, setDraft] = useState("");
  const picker = useRef<HTMLInputElement>(null);
  const sendable = !locked && draft.trim() !== "";

  function submit() {
    if (!sendable) return;
    onSend(draft.trim());
    setDraft("");
  }

  return (
    <form className="composer" onSubmit={(e) => { e.preventDefault(); submit(); }}>
      {notice !== null && <p className="composer-notice" role="status">{notice}</p>}
      <button type="button" className="glyph" aria-label={texts.attach}
              disabled={locked || photosLocked}
              onClick={() => picker.current!.click()}>
        <Icon name="camera" />
      </button>
      <input ref={picker} type="file" hidden data-testid="photo-input" accept="image/*"
             multiple
             onChange={(e) => {
               onPhotos([...e.target.files!]);
               e.target.value = "";
             }} />
      <input className="draft" value={draft} placeholder={texts.composerPlaceholder}
             disabled={locked} onChange={(e) => setDraft(e.target.value)} />
      <button type="submit" className="send" disabled={!sendable}>{texts.send}</button>
    </form>
  );
}
