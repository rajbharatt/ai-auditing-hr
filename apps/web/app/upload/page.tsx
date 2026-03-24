"use client";
import { useState, useCallback } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import type { ClassifiedDocument } from "@/lib/types";

const COMPANY_ID = 1;

export default function UploadPage() {
    const router = useRouter();
    const [files, setFiles] = useState<File[]>([]);
    const [uploadedDocs, setUploadedDocs] = useState<ClassifiedDocument[]>([]);
    const [status, setStatus] = useState<"idle" | "uploading" | "done" | "failed">("idle");
    const [errors, setErrors] = useState<string[]>([]);

    const onDrop = useCallback((e: React.DragEvent) => {
        e.preventDefault();
        setFiles(prev => [...prev, ...Array.from(e.dataTransfer.files)]);
    }, []);

    const handleUpload = async () => {
        if (files.length === 0) return;
        setStatus("uploading");
        setErrors([]);

        try {
            const result = await api.uploadDocuments(files, COMPANY_ID);

            // Append newly uploaded and classified docs
            setUploadedDocs(prev => [...prev, ...result.uploads]);
            setFiles([]); // Clear selected files after successful upload
            setStatus("done");
        } catch (err: unknown) {
            setStatus("failed");
            setErrors([err instanceof Error ? err.message : "Upload failed"]);
        }
    };

    const removeFile = (index: number) => {
        setFiles(files.filter((_, i) => i !== index));
    };

    return (
        <main style={{ maxWidth: 640, margin: "60px auto", padding: "0 24px", fontFamily: "system-ui, sans-serif" }}>
            <h1 style={{ fontSize: 26, fontWeight: 600, marginBottom: 6 }}>Upload Documents</h1>
            <p style={{ color: "#64748b", marginBottom: 36 }}>Upload HR documents to automatically classify them.</p>

            {/* Drop zone */}
            <div
                onDrop={onDrop}
                onDragOver={e => e.preventDefault()}
                onClick={() => document.getElementById("file-input")?.click()}
                style={{
                    border: "2px dashed #cbd5e1", borderRadius: 12, padding: "40px 24px",
                    textAlign: "center", cursor: "pointer", marginBottom: 24,
                    background: files.length > 0 ? "#f8fafc" : "transparent",
                    transition: "background 0.2s",
                }}
            >
                <input
                    id="file-input" type="file" multiple
                    accept=".pdf,.xlsx,.xls,.csv,.docx,.png,.jpg,.jpeg"
                    style={{ display: "none" }}
                    onChange={e => setFiles(prev => [...prev, ...Array.from(e.target.files ?? [])])}
                />
                {files.length === 0 ? (
                    <p style={{ color: "#94a3b8", margin: 0 }}>Drop files here or click to select</p>
                ) : (
                    <p style={{ color: "#334155", margin: 0, fontWeight: 500 }}>{files.length} file(s) selected.</p>
                )}
            </div>

            {/* Selected files list */}
            {files.length > 0 && (
                <div style={{ marginBottom: 24 }}>
                    <h3 style={{ fontSize: 14, fontWeight: 600, color: "#475569", marginBottom: 8 }}>Selected for upload:</h3>
                    {files.map((f, i) => (
                        <div key={i} style={{ display: "flex", justifyContent: "space-between", padding: "8px 12px", background: "#f1f5f9", borderRadius: 6, marginBottom: 8 }}>
                            <span style={{ color: "#334155", fontSize: 14 }}>{f.name} <span style={{ color: "#94a3b8" }}>({(f.size / 1024).toFixed(1)} KB)</span></span>
                            <button onClick={(e) => { e.stopPropagation(); removeFile(i); }} style={{ background: "none", border: "none", color: "#ef4444", cursor: "pointer" }}>✕</button>
                        </div>
                    ))}
                </div>
            )}

            {/* Upload button */}
            <button
                onClick={handleUpload}
                disabled={files.length === 0 || status === "uploading"}
                style={{
                    width: "100%", padding: "13px 0", borderRadius: 8, border: "none", fontSize: 16,
                    fontWeight: 500, cursor: files.length > 0 && status !== "uploading" ? "pointer" : "not-allowed",
                    background: files.length > 0 && status !== "uploading" ? "#6366f1" : "#e2e8f0",
                    color: files.length > 0 && status !== "uploading" ? "#fff" : "#94a3b8",
                    transition: "background 0.2s",
                }}
            >
                {status === "uploading" ? "Uploading & Classifying..." : "Upload & Classify"}
            </button>

            {/* Uploaded and Classified files */}
            {uploadedDocs.length > 0 && (
                <div style={{ marginTop: 40 }}>
                    <h2 style={{ fontSize: 20, fontWeight: 600, marginBottom: 16 }}>Uploaded Documents</h2>
                    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                        {uploadedDocs.map((doc, idx) => (
                            <div key={`${doc.id}-${idx}`} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", padding: "16px", background: "#fff", border: "1px solid #e2e8f0", borderRadius: 8, boxShadow: "0 1px 2px rgba(0,0,0,0.05)" }}>
                                <div>
                                    <p style={{ margin: "0 0 4px 0", fontWeight: 500, color: "#0f172a" }}>{doc.filename}</p>
                                    <p style={{ margin: 0, fontSize: 13, color: "#64748b" }}>Status: {doc.status}</p>
                                </div>
                                <div style={{ background: "#f0fdf4", color: "#16a34a", padding: "6px 12px", borderRadius: 20, fontSize: 13, fontWeight: 500, border: "1px solid #bbf7d0", textTransform: "capitalize" }}>
                                    {doc.doc_type.replace(/_/g, " ")}
                                </div>
                            </div>
                        ))}
                    </div>
                </div>
            )}

            {/* Errors */}
            {errors.map((e, i) => (
                <p key={i} style={{ color: "#ef4444", marginTop: 16, fontSize: 14 }}>{e}</p>
            ))}
        </main>
    );
}
