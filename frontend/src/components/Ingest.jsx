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
        setFiles((prev) => [...prev, ...incoming]);
        setStatus(null);
    };

    const removeFile = (index) => {
        setFiles((prev) => prev.filter((_, idx) => idx !== index));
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
                message: `Added ${count} source${count > 1 ? "s" : ""} to your knowledge base.`,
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

    return (
        <form onSubmit={handleSubmit} className="ingest-container">
            <div
                className={`drop-zone ${isDragging ? "dragging" : ""}`}
                onDragOver={(e) => {
                    e.preventDefault();
                    setIsDragging(true);
                }}
                onDragLeave={() => setIsDragging(false)}
                onDrop={handleDrop}
                onClick={() => fileInputRef.current?.click()}
            >
                <input
                    ref={fileInputRef}
                    type="file"
                    multiple
                    accept=".pdf,.xlsx,.xlsm,.csv,.docx,.png,.jpg,.jpeg,.webp,.txt,.md"
                    hidden
                    onChange={(e) => addFiles(e.target.files)}
                />
                <i className="ri-upload-cloud-2-line upload-icon"></i>
                <p className="drop-text">Drop PDFs, Excel, Images, or Docs</p>
                <span className="file-hint">Auto-detects tables, scanned pages & charts</span>
            </div>

            {files.length > 0 && (
                <div className="queued-files">
                    {files.map((f, idx) => (
                        <div key={`${f.name}-${idx}`} className="queued-file-chip">
                            <span title={f.name}>{f.name}</span>
                            <button type="button" onClick={() => removeFile(idx)}>
                                ×
                            </button>
                        </div>
                    ))}
                </div>
            )}

            <textarea
                className="note-textarea"
                rows={3}
                placeholder="Paste website URLs or quick notes here..."
                value={text}
                onChange={(e) => setText(e.target.value)}
            />

            <button
                type="submit"
                className="ingest-btn"
                disabled={loading || (!files.length && !text.trim())}
            >
                {loading ? "Analyzing & Indexing..." : "Add to Knowledge Base"}
            </button>

            {status && (
                <div className={`status-msg ${status.type}`}>
                    {status.message}
                </div>
            )}
        </form>
    );
}

export default Ingest;