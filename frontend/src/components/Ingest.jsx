import { useRef, useState } from "react";
import { ingestAuto } from "../services/api";
import "../styles/ingest.css";

function Ingest({ onIngestComplete }) {
    const [files, setFiles] = useState([]);
    const [text, setText] = useState("");
    const [isDragging, setIsDragging] = useState(false);
    const [loading, setLoading] = useState(false);
    const [status, setStatus] = useState(null);
    const fileInputRef = useRef(null);

    const addFiles = (incomingList) => {
        const incoming = Array.from(incomingList || []);
        if (!incoming.length) return;

        setFiles((prev) => {
            const existingKeys = new Set(prev.map((f) => `${f.name}-${f.size}-${f.lastModified}`));
            const uniqueNew = incoming.filter(
                (f) => !existingKeys.has(`${f.name}-${f.size}-${f.lastModified}`)
            );
            return [...prev, ...uniqueNew];
        });
        setStatus(null);
    };

    const removeFile = (index) => {
        setFiles((prev) => prev.filter((_, idx) => idx !== index));
    };

    const handlePaste = (e) => {
        const clipboard = e.clipboardData;
        if (!clipboard) return;

        // 1. Check clipboardData.files (copied files from file manager)
        let pastedFiles = Array.from(clipboard.files || []);

        // 2. Fallback to clipboardData.items (copied screenshots / images)
        if (pastedFiles.length === 0 && clipboard.items) {
            for (const item of Array.from(clipboard.items)) {
                if (item.kind === "file") {
                    const file = item.getAsFile();
                    if (file) {
                        // Give pasted screenshots a readable timestamped name
                        const namedFile =
                            file.name === "image.png"
                                ? new File([file], `pasted-image-${Date.now()}.png`, {
                                      type: file.type,
                                  })
                                : file;
                        pastedFiles.push(namedFile);
                    }
                }
            }
        }

        if (pastedFiles.length > 0) {
            // Stop the browser from pasting the file path string into the textarea
            e.preventDefault();
            addFiles(pastedFiles);
            return;
        }

        // 3. Guard against browsers that only expose a local file:// path on paste
        const pastedText = clipboard.getData("text/plain")?.trim() || "";
        if (pastedText.startsWith("file://") || /^(\/home\/|\/Users\/|[A-Za-z]:\\)/.test(pastedText)) {
            e.preventDefault();
            setStatus({
                type: "error",
                message: "Your browser blocked direct path paste. Drag & drop the file or click the upload box.",
            });
        }
    };

    const handleDrop = (e) => {
        e.preventDefault();
        setIsDragging(false);
        addFiles(e.dataTransfer.files);
    };

    const handleSubmit = async (e) => {
        e.preventDefault();
        if ((!files.length && !text.trim()) || loading) return;

        setLoading(true);
        setStatus(null);

        try {
            const res = await ingestAuto({ files, text });
            const count = res.ingested?.length || 1;
            setStatus({
                type: "success",
                message: `Indexed ${count} source${count > 1 ? "s" : ""} successfully.`,
            });
            setFiles([]);
            setText("");
            if (fileInputRef.current) fileInputRef.current.value = "";
            onIngestComplete?.();
        } catch (err) {
            setStatus({
                type: "error",
                message: err.message || "Failed to process sources.",
            });
        } finally {
            setLoading(false);
        }
    };

    const getFileBadgeIcon = (fileName) => {
        const lower = fileName.toLowerCase();
        if (lower.endsWith(".pdf")) return "ri-file-pdf-2-line";
        if (lower.endsWith(".xlsx") || lower.endsWith(".xlsm") || lower.endsWith(".csv"))
            return "ri-file-excel-2-line";
        if (/\.(png|jpg|jpeg|webp)$/.test(lower)) return "ri-image-2-line";
        if (lower.endsWith(".docx")) return "ri-file-word-2-line";
        return "ri-file-text-line";
    };

    return (
        <form onSubmit={handleSubmit} onPaste={handlePaste} className="ingest-container">
            <div
                className={`drop-zone ${isDragging ? "dragging" : ""}`}
                tabIndex={0}
                role="button"
                onDragOver={(e) => {
                    e.preventDefault();
                    setIsDragging(true);
                }}
                onDragLeave={() => setIsDragging(false)}
                onDrop={handleDrop}
                onClick={() => fileInputRef.current?.click()}
                onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        fileInputRef.current?.click();
                    }
                }}
            >
                <input
                    ref={fileInputRef}
                    type="file"
                    multiple
                    accept=".pdf,.xlsx,.xlsm,.csv,.docx,.png,.jpg,.jpeg,.webp,.txt,.md"
                    hidden
                    onChange={(e) => addFiles(e.target.files)}
                />
                <div className="drop-zone-icon-wrap">
                    <i className="ri-upload-cloud-2-line"></i>
                </div>
                <p className="drop-text">Drop, paste (Ctrl+V), or browse files</p>
                <span className="file-hint">PDF, Excel, Images, Word, Text</span>
            </div>

            {files.length > 0 && (
                <div className="queued-files">
                    {files.map((f, idx) => (
                        <div key={`${f.name}-${idx}`} className="queued-file-chip">
                            <i className={getFileBadgeIcon(f.name)}></i>
                            <span className="queued-file-name" title={f.name}>
                                {f.name}
                            </span>
                            <button
                                type="button"
                                className="queued-remove-btn"
                                onClick={() => removeFile(idx)}
                                title="Remove file"
                            >
                                <i className="ri-close-line"></i>
                            </button>
                        </div>
                    ))}
                </div>
            )}

            <div className="smart-input-box">
                <textarea
                    className="note-textarea"
                    rows={2}
                    placeholder="Paste URLs, notes, or Ctrl+V files/images..."
                    value={text}
                    onChange={(e) => {
                        setText(e.target.value);
                        if (status?.type === "error") setStatus(null);
                    }}
                />
            </div>

            <button
                type="submit"
                className="ingest-btn"
                disabled={loading || (!files.length && !text.trim())}
            >
                {loading ? (
                    <>
                        <i className="ri-loader-4-line spin-icon"></i> Processing...
                    </>
                ) : (
                    <>
                        <i className="ri-add-circle-line"></i> Add to Knowledge Base
                    </>
                )}
            </button>

            {status && (
                <div className={`status-msg ${status.type}`}>
                    <i
                        className={
                            status.type === "success"
                                ? "ri-checkbox-circle-line"
                                : "ri-error-warning-line"
                        }
                    ></i>
                    <span>{status.message}</span>
                </div>
            )}
        </form>
    );
}

export default Ingest;