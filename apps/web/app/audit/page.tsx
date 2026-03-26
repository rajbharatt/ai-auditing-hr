"use client";

import React, { useState, useRef, useEffect } from "react";
import { ArrowRight, ArrowLeft } from "lucide-react";
import { api } from "@/lib/api";
import type { ClassifiedDocument, ExtractedDocumentData, AuditReport, AuditResult } from "@/lib/types";

const STEPS = [
    { label: "Upload" },
    { label: "Validate & classify" },
    { label: "Extract data" },
    { label: "Confirm audit rules" },
    { label: "Run audit" },
    { label: "Report" },
];

type RuleItem = { id: string; name: string; desc: string; on: boolean };
type RuleGroup = { group: string; items: RuleItem[] };

const INITIAL_RULES: RuleGroup[] = [
    {
        group: "Attendance Compliance",
        items: [
            {
                id: "attendance_match",
                name: "Attendance Matched with Attendance Register & Salary Sheet",
                desc: "For each employee — check that total days, actual days and incentive days match between salary sheet and attendance register.",
                on: true,
            },
        ],
    },
    {
        group: "OT Compliance",
        items: [
            {
                id: "ot_match",
                name: "OT Hours & Amount Matched with OT Register & Salary Sheet",
                desc: "For each employee — check that OT hours and OT amount match between the OT register and the salary sheet.",
                on: true,
            },
        ],
    },
    {
        group: "EPFO Compliance",
        items: [
            {
                id: "epfo_12_percent",
                name: "12% EPFO Verify with EPFO Wages in Salary Sheet",
                desc: "For each employee — check that the EPFO column amount equals 12% of EPFO wages in the salary sheet.",
                on: true,
            },
        ],
    },
];

type UploadItem = ClassifiedDocument;

export default function AuditFlowPage() {
    const [current, setCurrent] = useState(0);
    const [ruleState, setRuleState] = useState<Record<string, boolean>>(() => {
        const s: Record<string, boolean> = {};
        INITIAL_RULES.forEach((g) => g.items.forEach((r) => (s[r.id] = r.on)));
        return s;
    });

    // Data Integration States
    const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
    const [sessionId, setSessionId] = useState<string | null>(null);
    const [serverUploads, setServerUploads] = useState<UploadItem[]>([]);
    const [isUploading, setIsUploading] = useState(false);
    const [isStartingProcess, setIsStartingProcess] = useState(false);
    const [processError, setProcessError] = useState<string | null>(null);
    const [extractionStatus, setExtractionStatus] = useState<"idle" | "processing" | "complete" | "failed">("idle");
    const [extractionErrors, setExtractionErrors] = useState<string[]>([]);

    // Audit States
    const [auditReport, setAuditReport] = useState<AuditReport | null>(null);
    const [isRunningAudit, setIsRunningAudit] = useState(false);
    const [auditError, setAuditError] = useState<string | null>(null);

    const handleStartDocumentProcessing = async () => {
        if (!sessionId) {
            setProcessError("Session not found. Upload files again.");
            return;
        }

        setIsStartingProcess(true);
        setProcessError(null);
        setExtractionErrors([]);

        try {
            const processResult = await api.processDocuments(sessionId);
            setServerUploads(processResult.uploads);
            setExtractionStatus(processResult.status);
            setExtractionErrors(processResult.errors ?? []);
            setCurrent(2);
        } catch (error) {
            const message = error instanceof Error ? error.message : "Failed to start document processing.";
            setProcessError(message);
        } finally {
            setIsStartingProcess(false);
        }
    };

    const handleRunAudit = async () => {
        if (!sessionId) {
            setAuditError("Session not found. Upload and process documents first.");
            return;
        }
        setIsRunningAudit(true);
        setAuditError(null);
        setAuditReport(null);
        setCurrent(4);
        try {
            const report = await api.runAudit(sessionId);
            setAuditReport(report);
        } catch (error) {
            const message = error instanceof Error ? error.message : "Audit failed — please try again.";
            setAuditError(message);
        } finally {
            setIsRunningAudit(false);
        }
    };

    const toggleRule = (id: string, val: boolean) => {
        setRuleState((prev) => ({ ...prev, [id]: val }));
    };

    const computeActiveRules = () => Object.values(ruleState).filter(Boolean).length;
    const totalRules = Object.keys(ruleState).length;

    return (
        <div className="min-h-screen bg-[#0d0e0f] text-[#d4d8dd] font-sans text-[14px]">
            <div className="max-w-4xl mx-auto">
                {/* Stepper Wrap */}
                <div className="bg-[#0d0e0f] pt-[14px] px-5 overflow-x-auto scrollbar-none">
                    <div className="flex items-center gap-0 w-max">
                        {STEPS.map((s, i) => {
                            let cls = "flex items-center gap-[7px] py-[7px] px-4 rounded-full text-[13px] font-medium whitespace-nowrap border shrink-0 transition-all ";
                            let dotHtml;

                            if (i < current) {
                                cls += "bg-[#1a2e1e] border-[#2d5a35] text-[#4ade80]";
                                dotHtml = <span className="text-[12px] font-semibold">✓</span>;
                            } else if (i === current) {
                                cls += "bg-[#1e2530] border-[#3b5b8f] text-[#d4d8dd]";
                                dotHtml = <div className="w-2 h-2 rounded-full bg-[#4f8ef7] shrink-0"></div>;
                            } else {
                                cls += "bg-[#1a1c1f] border-[#2a2d31] text-[#6b7280]";
                                dotHtml = <div className="w-2 h-2 rounded-full bg-current shrink-0"></div>;
                            }

                            return (
                                <div key={i} className={cls}>
                                    {dotHtml}
                                    {s.label}
                                </div>
                            );
                        })}
                    </div>
                </div>

                {/* Panel Wrap */}
                <div className="p-5 pb-8">
                    <div className="bg-[#181a1d] border border-[#252830] rounded-[14px] pt-7 px-7 pb-6 shadow-xl animate-in fade-in slide-in-from-bottom-2 duration-300">
                        {current === 0 && (
                            <RenderUpload
                                selectedFiles={selectedFiles}
                                setSelectedFiles={setSelectedFiles}
                                isUploading={isUploading}
                                setIsUploading={setIsUploading}
                                setSessionId={setSessionId}
                                setServerUploads={setServerUploads}
                                onNext={() => setCurrent(1)}
                            />
                        )}
                        {current === 1 && (
                            <RenderValidate
                                sessionId={sessionId}
                                serverUploads={serverUploads}
                                setServerUploads={setServerUploads}
                                isStartingProcess={isStartingProcess}
                                processError={processError}
                                onPrev={() => setCurrent(0)}
                                onProcess={handleStartDocumentProcessing}
                            />
                        )}
                        {current === 2 && (
                            <RenderExtract
                                sessionId={sessionId}
                                serverUploads={serverUploads}
                                setServerUploads={setServerUploads}
                                extractionStatus={extractionStatus}
                                setExtractionStatus={setExtractionStatus}
                                extractionErrors={extractionErrors}
                                setExtractionErrors={setExtractionErrors}
                                onPrev={() => setCurrent(1)}
                                onNext={() => setCurrent(3)}
                            />
                        )}
                        {current === 3 && (
                            <RenderRules
                                ruleState={ruleState}
                                toggleRule={toggleRule}
                                active={computeActiveRules()}
                                total={totalRules}
                                onPrev={() => setCurrent(2)}
                                onNext={handleRunAudit}
                            />
                        )}
                        {current === 4 && (
                            <RenderAudit
                                activeRulesCount={computeActiveRules()}
                                isRunning={isRunningAudit}
                                auditReport={auditReport}
                                auditError={auditError}
                                onPrev={() => setCurrent(3)}
                                onNext={() => setCurrent(5)}
                                onRetry={handleRunAudit}
                            />
                        )}
                        {current === 5 && (
                            <RenderReport
                                auditReport={auditReport}
                                onPrev={() => setCurrent(4)}
                            />
                        )}
                    </div>
                </div>
            </div>
        </div>
    );
}

// ------ Sub Components ------

function RenderUpload({
    selectedFiles,
    setSelectedFiles,
    isUploading,
    setIsUploading,
    setSessionId,
    setServerUploads,
    onNext
}: {
    selectedFiles: File[];
    setSelectedFiles: React.Dispatch<React.SetStateAction<File[]>>;
    isUploading: boolean;
    setIsUploading: (val: boolean) => void;
    setSessionId: (val: string) => void;
    setServerUploads: (val: UploadItem[]) => void;
    onNext: () => void;
}) {
    const fileInputRef = useRef<HTMLInputElement>(null);

    const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
        if (e.target.files) {
            const newFiles = Array.from(e.target.files);
            setSelectedFiles((prev) => [...prev, ...newFiles]);
        }
    };

    const handleDragOver = (e: React.DragEvent) => {
        e.preventDefault();
    };

    const handleDrop = (e: React.DragEvent) => {
        e.preventDefault();
        if (e.dataTransfer.files) {
            const newFiles = Array.from(e.dataTransfer.files);
            setSelectedFiles((prev) => [...prev, ...newFiles]);
        }
    };

    const handleUploadLaunch = async () => {
        if (selectedFiles.length === 0) return;
        setIsUploading(true);

        try {
            const formData = new FormData();
            selectedFiles.forEach((file) => {
                formData.append("files", file);
            });
            // Assuming demo company 1 is active
            formData.append("company_id", "1");

            const res = await fetch("http://localhost:8000/api/upload", {
                method: "POST",
                body: formData,
            });

            if (!res.ok) throw new Error("Upload failed");

            const data = await res.json();
            setSessionId(data.session_id);
            setServerUploads(data.uploads);
            onNext(); // Navigate instantly
        } catch (err) {
            console.error(err);
            alert("Error occurred starting upload.");
        } finally {
            setIsUploading(false);
        }
    };

    return (
        <>
            <h2 className="text-[20px] font-semibold text-[#e2e5e9] mb-1.5 tracking-[-0.2px]">Upload documents</h2>
            <p className="text-[13px] text-[#6b7280] mb-6 leading-[1.6]">Upload all HR documents for the audit period. Supported: PDF, Excel, CSV, DOCX.</p>

            <input
                type="file"
                multiple
                ref={fileInputRef}
                onChange={handleFileChange}
                className="hidden"
            />

            <div
                className="border-[1.5px] border-dashed border-[#2e323a] rounded-[10px] py-9 px-7 text-center cursor-pointer bg-[#1a1d22] text-[#6b7280] text-[14px] mb-[18px] transition-all hover:border-[#4f8ef7] hover:bg-[#111828] hover:text-[#9ba3af] group"
                onClick={() => fileInputRef.current?.click()}
                onDragOver={handleDragOver}
                onDrop={handleDrop}
            >
                <div className="text-[28px] mb-2 group-hover:-translate-y-1 transition-transform inline-block">⬆</div>
                <div>
                    Drop files here or <span className="text-[#4f8ef7] font-medium">browse</span>
                </div>
            </div>

            {selectedFiles.map((f, idx) => (
                <div key={idx} className="flex items-center justify-between p-3.5 px-[18px] bg-[#1e2025] border border-[#252830] rounded-[10px] mb-2">
                    <div>
                        <div className="text-[14px] font-medium text-[#d4d8dd] mb-1">{f.name}</div>
                        <div className="text-[12px] text-[#6b7280] flex items-center gap-1">{(f.size / 1024).toFixed(1)} KB · ready to upload</div>
                    </div>
                    <span className="inline-flex items-center py-[5px] px-[14px] rounded-full text-[12px] font-medium whitespace-nowrap shrink-0 bg-[#1a2e1e] border border-[#2d5a35] text-[#4ade80]">Ready</span>
                </div>
            ))}

            <div className="flex justify-between items-center mt-6">
                <span className="text-[13px] text-[#6b7280]">{selectedFiles.length} files selected</span>
                <button
                    onClick={handleUploadLaunch}
                    disabled={selectedFiles.length === 0 || isUploading}
                    className="py-2.5 px-[22px] rounded-[9px] text-[14px] font-medium cursor-pointer inline-flex items-center gap-1.5 transition-all bg-[#1e2025] text-[#d4d8dd] border border-[#3a3f4a] hover:border-[#5a6070] hover:bg-[#252830] disabled:opacity-50"
                >
                    {isUploading ? "Uploading..." : "Validate documents"} <ArrowRight className="w-4 h-4 ml-1" />
                </button>
            </div>
        </>
    );
}

function RenderValidate({
    sessionId,
    serverUploads,
    setServerUploads,
    isStartingProcess,
    processError,
    onPrev,
    onProcess
}: {
    sessionId: string | null;
    serverUploads: UploadItem[];
    setServerUploads: (val: UploadItem[]) => void;
    isStartingProcess: boolean;
    processError: string | null;
    onPrev: () => void;
    onProcess: () => Promise<void>;
}) {

    const allClassified = serverUploads.length > 0 && serverUploads.every(row => row.doc_type !== "classifying...");

    useEffect(() => {
        if (!sessionId || allClassified) return;

        const interval = setInterval(async () => {
            try {
                const res = await fetch(`http://localhost:8000/api/upload/${sessionId}/status`);
                if (res.ok) {
                    const data = await res.json();
                    if (data.uploads) {
                        setServerUploads(data.uploads);
                    }
                }
            } catch (err) {
                console.error("Polling error", err);
            }
        }, 1500);

        return () => clearInterval(interval);
    }, [sessionId, allClassified, setServerUploads]);

    return (
        <>
            <h2 className="text-[20px] font-semibold text-[#e2e5e9] mb-1.5 tracking-[-0.2px]">Validate & classify</h2>
            <p className="text-[13px] text-[#6b7280] mb-6 leading-[1.6]">Each file is checked for readability, then classified by content — not by filename.</p>

            {serverUploads.map((f, idx) => {
                const isClassifying = f.doc_type === "classifying...";
                return (
                    <div key={idx} className="flex items-center gap-3 py-[13px] px-[18px] bg-[#1e2025] border border-[#252830] rounded-[10px] mb-2 text-[13px]">
                        <span className="flex-1 text-[#9ba3af] font-mono text-[12px] min-w-[160px] truncate">{f.filename}</span>
                        <span className="text-[#444850] text-[15px]">→</span>

                        {isClassifying ? (
                            <span className="py-1 px-3 rounded-full text-[12px] font-medium bg-[#22252a] border border-[#2e323a] text-[#6b7280] animate-pulse">
                                Classifying...
                            </span>
                        ) : (
                            <span className="py-1 px-3 rounded-full text-[12px] font-medium bg-[#1a2535] border border-[#2a4a6b] text-[#60a5fa]">
                                {f.doc_type}
                            </span>
                        )}

                        <span className="flex-1"></span>

                        {isClassifying ? (
                            <span className="inline-flex items-center py-[5px] px-[14px] rounded-full text-[12px] font-medium whitespace-nowrap shrink-0 bg-[#241e10] border border-[#4a3810] text-[#fbbf24]">Pending</span>
                        ) : (
                            <span className="inline-flex items-center py-[5px] px-[14px] rounded-full text-[12px] font-medium whitespace-nowrap shrink-0 bg-[#1a2e1e] border border-[#2d5a35] text-[#4ade80]">Classified</span>
                        )}
                    </div>
                );
            })}

            {allClassified && (
                <div className="p-3 px-4 rounded-[10px] text-[13px] leading-[1.6] mt-4 mb-1 bg-[#0e1828] border border-[#1a3050] text-[#60a5fa] animate-in fade-in duration-500">
                    All {serverUploads.length} documents classified successfully. No duplicates detected.
                </div>
            )}

            {processError && (
                <div className="p-3 px-4 rounded-[10px] text-[13px] leading-[1.6] mt-4 mb-1 bg-[#2a1515] border border-[#4a1f1f] text-[#f87171]">
                    {processError}
                </div>
            )}

            <div className="flex justify-between items-center mt-6">
                <button
                    onClick={onPrev}
                    className="py-2.5 px-[22px] rounded-[9px] text-[14px] font-medium cursor-pointer inline-flex items-center gap-1.5 transition-all bg-[#1e2025] text-[#9ba3af] border border-[#2e323a] hover:border-[#444850] hover:text-[#d4d8dd]"
                >
                    <ArrowLeft className="w-4 h-4 mr-1" /> Back
                </button>
                <button
                    onClick={() => void onProcess()}
                    disabled={!allClassified || isStartingProcess}
                    className="py-2.5 px-[22px] rounded-[9px] text-[14px] font-medium inline-flex items-center gap-1.5 transition-all bg-[#1e2025] text-[#d4d8dd] border border-[#3a3f4a] hover:border-[#5a6070] hover:bg-[#252830] disabled:opacity-30 disabled:cursor-not-allowed"
                >
                    {isStartingProcess ? "Starting..." : "Process documents"} <ArrowRight className="w-4 h-4 ml-1" />
                </button>
            </div>
        </>
    );
}

function RenderExtract({
    sessionId,
    serverUploads,
    setServerUploads,
    extractionStatus,
    setExtractionStatus,
    extractionErrors,
    setExtractionErrors,
    onPrev,
    onNext,
}: {
    sessionId: string | null;
    serverUploads: UploadItem[];
    setServerUploads: (val: UploadItem[]) => void;
    extractionStatus: "idle" | "processing" | "complete" | "failed";
    setExtractionStatus: (val: "idle" | "processing" | "complete" | "failed") => void;
    extractionErrors: string[];
    setExtractionErrors: React.Dispatch<React.SetStateAction<string[]>>;
    onPrev: () => void;
    onNext: () => void;
}) {
    const [selectedUploadId, setSelectedUploadId] = useState<number | null>(null);
    const [detailsLoadingUploadId, setDetailsLoadingUploadId] = useState<number | null>(null);
    const [detailsError, setDetailsError] = useState<string | null>(null);
    const [extractedCache, setExtractedCache] = useState<Record<number, ExtractedDocumentData>>({});

    useEffect(() => {
        if (!sessionId || extractionStatus !== "processing") return;

        const interval = setInterval(async () => {
            try {
                const status = await api.getStatus(sessionId);
                const nextStatus = status.status === "complete" || status.status === "failed" ? status.status : "processing";
                setExtractionStatus(nextStatus);
                if (status.uploads) {
                    setServerUploads(status.uploads);
                }
                if (status.errors?.length) {
                    setExtractionErrors(status.errors);
                }
            } catch (error) {
                const message = error instanceof Error ? error.message : "Failed to fetch processing status.";
                setExtractionStatus("failed");
                setExtractionErrors((prev) => (prev.includes(message) ? prev : [...prev, message]));
            }
        }, 1500);

        return () => clearInterval(interval);
    }, [sessionId, extractionStatus, setExtractionStatus, setServerUploads, setExtractionErrors]);

    useEffect(() => {
        if (serverUploads.length === 0) return;
        setSelectedUploadId((prev) => prev ?? serverUploads[0].id);
    }, [serverUploads]);

    const handleSelectUpload = async (upload: UploadItem) => {
        setSelectedUploadId(upload.id);
        setDetailsError(null);

        if (!sessionId || extractedCache[upload.id] || upload.status === "processing") return;

        setDetailsLoadingUploadId(upload.id);
        try {
            const extracted = await api.getExtractedDocumentData(sessionId, upload.id);
            setExtractedCache((prev) => ({ ...prev, [upload.id]: extracted }));
        } catch (error) {
            const message = error instanceof Error ? error.message : "Failed to load extracted data.";
            setDetailsError(message);
        } finally {
            setDetailsLoadingUploadId(null);
        }
    };

    const selectedData = selectedUploadId ? extractedCache[selectedUploadId] : null;
    const allComplete = serverUploads.length > 0 && serverUploads.every((upload) => upload.status !== "processing");

    const renderStatusBadge = (status: string) => {
        if (status === "complete") {
            return <span className="inline-flex items-center py-[5px] px-[14px] rounded-full text-[12px] font-medium whitespace-nowrap shrink-0 bg-[#1a2e1e] border border-[#2d5a35] text-[#4ade80]">Complete</span>;
        }
        if (status === "failed") {
            return <span className="inline-flex items-center py-[5px] px-[14px] rounded-full text-[12px] font-medium whitespace-nowrap shrink-0 bg-[#2a1515] border border-[#4a1f1f] text-[#f87171]">Failed</span>;
        }
        return <span className="inline-flex items-center py-[5px] px-[14px] rounded-full text-[12px] font-medium whitespace-nowrap shrink-0 bg-[#241e10] border border-[#4a3810] text-[#fbbf24]">Processing</span>;
    };

    return (
        <>
            <h2 className="text-[20px] font-semibold text-[#e2e5e9] mb-1.5 tracking-[-0.2px]">Extract & store data</h2>
            <p className="text-[13px] text-[#6b7280] mb-6 leading-[1.6]">Documents are processed one by one and stored in local database tables.</p>

            <div className="space-y-2">
                {serverUploads.map((upload, index) => {
                    const isSelected = selectedUploadId === upload.id;
                    return (
                        <button
                            key={upload.id}
                            type="button"
                            aria-label={`View extracted data for ${upload.filename}`}
                            onClick={() => void handleSelectUpload(upload)}
                            className={`w-full flex items-center justify-between p-3.5 px-[18px] bg-[#1e2025] border rounded-[10px] mb-2 text-left transition-all ${isSelected ? "border-[#4f8ef7]" : "border-[#252830] hover:border-[#3a3f4a]"}`}
                        >
                            <div>
                                <div className="text-[14px] font-medium text-[#d4d8dd] mb-1">
                                    {index + 1}. {upload.filename}
                                </div>
                                <div className="text-[12px] text-[#6b7280] flex items-center gap-1">
                                    Type: {upload.doc_type}
                                </div>
                            </div>
                            {renderStatusBadge(upload.status)}
                        </button>
                    );
                })}
            </div>

            {extractionStatus === "processing" && (
                <div className="p-3 px-4 rounded-[10px] text-[13px] leading-[1.6] mt-4 mb-1 bg-[#0e1828] border border-[#1a3050] text-[#60a5fa]">
                    Processing documents sequentially. Click a completed file to preview extracted rows.
                </div>
            )}

            {extractionStatus === "complete" && (
                <div className="p-3 px-4 rounded-[10px] text-[13px] leading-[1.6] mt-4 mb-1 bg-[#0e1f12] border border-[#1e4025] text-[#4ade80]">
                    All {serverUploads.length} documents processed. Select a file to view extracted data.
                </div>
            )}

            {extractionErrors.length > 0 && (
                <div className="p-3 px-4 rounded-[10px] text-[13px] leading-[1.6] mt-4 mb-1 bg-[#2a1515] border border-[#4a1f1f] text-[#f87171]">
                    {extractionErrors.join(" | ")}
                </div>
            )}

            <div className="mt-4 rounded-[10px] border border-[#252830] overflow-hidden">
                <div className="px-4 py-3 bg-[#1e2025] border-b border-[#252830] text-[13px] text-[#9ba3af]">
                    Extracted table preview
                </div>

                {detailsLoadingUploadId && (
                    <div className="p-4 text-[13px] text-[#9ba3af]">Loading extracted data...</div>
                )}

                {detailsError && (
                    <div className="p-4 text-[13px] text-[#f87171]">{detailsError}</div>
                )}

                {!detailsLoadingUploadId && !detailsError && selectedUploadId && !selectedData && (
                    <div className="p-4 text-[13px] text-[#9ba3af]">
                        Select a completed file to load extracted rows.
                    </div>
                )}

                {!detailsLoadingUploadId && !detailsError && selectedData && selectedData.row_count === 0 && (
                    <div className="p-4 text-[13px] text-[#9ba3af]">
                        No rows extracted for this file yet.
                    </div>
                )}

                {!detailsLoadingUploadId && !detailsError && selectedData && selectedData.row_count > 0 && (
                    <div className="overflow-x-auto">
                        <table className="min-w-full text-[12px]">
                            <thead className="bg-[#1a1c1f] border-b border-[#252830]">
                                <tr>
                                    {selectedData.columns.map((column) => (
                                        <th key={column} className="text-left px-3 py-2 text-[#9ba3af] font-medium whitespace-nowrap">
                                            {column}
                                        </th>
                                    ))}
                                </tr>
                            </thead>
                            <tbody>
                                {selectedData.rows.map((row, rowIndex) => (
                                    <tr key={rowIndex} className="border-b border-[#252830]">
                                        {selectedData.columns.map((column) => (
                                            <td key={`${rowIndex}-${column}`} className="px-3 py-2 text-[#d4d8dd] whitespace-nowrap">
                                                {row[column] !== null && row[column] !== undefined && row[column] !== "" ? String(row[column]) : "-"}
                                            </td>
                                        ))}
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                )}
            </div>

            <div className="flex justify-between items-center mt-6">
                <button
                    onClick={onPrev}
                    className="py-2.5 px-[22px] rounded-[9px] text-[14px] font-medium cursor-pointer inline-flex items-center gap-1.5 transition-all bg-[#1e2025] text-[#9ba3af] border border-[#2e323a] hover:border-[#444850] hover:text-[#d4d8dd]"
                >
                    <ArrowLeft className="w-4 h-4 mr-1" /> Back
                </button>
                <button
                    onClick={onNext}
                    disabled={!allComplete}
                    className="py-2.5 px-[22px] rounded-[9px] text-[14px] font-medium cursor-pointer inline-flex items-center gap-1.5 transition-all bg-[#1e2025] text-[#d4d8dd] border border-[#3a3f4a] hover:border-[#5a6070] hover:bg-[#252830] disabled:opacity-35 disabled:cursor-not-allowed"
                >
                    Confirm audit rules <ArrowRight className="w-4 h-4 ml-1" />
                </button>
            </div>
        </>
    );
}

function RenderRules({
    ruleState,
    toggleRule,
    active,
    total,
    onPrev,
    onNext,
}: {
    ruleState: Record<string, boolean>;
    toggleRule: (id: string, val: boolean) => void;
    active: number;
    total: number;
    onPrev: () => void;
    onNext: () => void;
}) {
    return (
        <>
            <h2 className="text-[20px] font-semibold text-[#e2e5e9] mb-1.5 tracking-[-0.2px]">Confirm audit rules</h2>
            <p className="text-[13px] text-[#6b7280] mb-6 leading-[1.6]">Toggle off any rule you want to skip this run. {active} of {total} rules active.</p>

            {INITIAL_RULES.map((g, gIdx) => (
                <div key={gIdx}>
                    <div className="text-[11px] font-semibold tracking-[0.07em] uppercase text-[#444850] mt-4 mb-2 ml-1 font-mono">
                        {g.group}
                    </div>
                    {g.items.map((r) => {
                        const isChecked = ruleState[r.id];
                        return (
                            <div key={r.id} className="flex items-start gap-3.5 py-[13px] px-[18px] bg-[#1e2025] border border-[#252830] rounded-[10px] mb-2 hover:border-[#3a3f4a] transition-colors cursor-pointer" onClick={() => toggleRule(r.id, !isChecked)}>
                                <div className="relative w-9 h-5 shrink-0 mt-[1px]">
                                    <div className={`absolute inset-0 rounded-[20px] transition-colors ${isChecked ? "bg-[#2d5a35]" : "bg-[#2e323a]"}`}></div>
                                    <div className={`absolute w-3.5 h-3.5 top-[3px] left-[3px] rounded-full transition-transform ${isChecked ? "bg-[#4ade80] translate-x-[16px]" : "bg-white"}`}></div>
                                </div>
                                <div>
                                    <div className="text-[13.5px] font-medium text-[#d4d8dd]">{r.name}</div>
                                    <div className="text-[12px] text-[#6b7280] mt-1 leading-[1.5]">{r.desc}</div>
                                </div>
                            </div>
                        );
                    })}
                </div>
            ))}

            <div className="flex justify-between items-center mt-6">
                <button
                    onClick={onPrev}
                    className="py-2.5 px-[22px] rounded-[9px] text-[14px] font-medium cursor-pointer inline-flex items-center gap-1.5 transition-all bg-[#1e2025] text-[#9ba3af] border border-[#2e323a] hover:border-[#444850] hover:text-[#d4d8dd]"
                >
                    <ArrowLeft className="w-4 h-4 mr-1" /> Back
                </button>
                <button
                    onClick={onNext}
                    disabled={active === 0}
                    className="py-2.5 px-[22px] rounded-[9px] text-[14px] font-medium inline-flex items-center gap-1.5 transition-all bg-[#1a2e1e] text-[#4ade80] border border-[#2d5a35] hover:bg-[#1f3823] disabled:opacity-35 disabled:cursor-not-allowed"
                >
                    Start audit <ArrowRight className="w-4 h-4 ml-1" />
                </button>
            </div>
        </>
    );
}

const RULE_LABELS: Record<string, string> = {
    attendance_match: "Attendance vs Attendance Register",
    ot_match: "OT Hours & Amount vs OT Register",
    epfo_12_percent: "12% EPFO vs EPFO Wages",
};

function RenderAudit({
    onPrev,
    onNext,
    onRetry,
    activeRulesCount,
    isRunning,
    auditReport,
    auditError,
}: {
    onPrev: () => void;
    onNext: () => void;
    onRetry: () => void;
    activeRulesCount: number;
    isRunning: boolean;
    auditReport: AuditReport | null;
    auditError: string | null;
}) {
    const stats = auditReport?.stats;

    // Per-rule result breakdown from the full results list
    const ruleBreakdown = React.useMemo(() => {
        if (!auditReport?.results) return [];
        const map: Record<string, { pass: number; fail: number; warn: number; label: string }> = {};
        for (const r of auditReport.results) {
            if (!map[r.rule_key]) {
                map[r.rule_key] = {
                    pass: 0, fail: 0, warn: 0,
                    label: RULE_LABELS[r.rule_key] ?? r.rule_name,
                };
            }
            if (r.status === "PASS") map[r.rule_key].pass++;
            else if (r.status === "FAIL") map[r.rule_key].fail++;
            else map[r.rule_key].warn++;
        }
        return Object.entries(map).map(([key, val]) => ({ key, ...val }));
    }, [auditReport]);

    return (
        <>
            <h2 className="text-[20px] font-semibold text-[#e2e5e9] mb-1.5 tracking-[-0.2px]">Running audit</h2>
            <p className="text-[13px] text-[#6b7280] mb-6 leading-[1.6]">
                {isRunning
                    ? "Evaluating rules against every employee. This may take a moment..."
                    : auditReport
                    ? "Audit complete. Review the results below."
                    : "Starting audit..."}
            </p>

            {isRunning && (
                <div className="p-4 rounded-[10px] bg-[#1a1d22] border border-[#252830] mb-5 flex items-center gap-3">
                    <div className="w-4 h-4 border-2 border-[#4f8ef7] border-t-transparent rounded-full animate-spin shrink-0" />
                    <span className="text-[13px] text-[#9ba3af]">
                        Running {activeRulesCount} audit {activeRulesCount === 1 ? "rule" : "rules"} on all employees…
                    </span>
                </div>
            )}

            {auditError && (
                <div className="p-4 rounded-[10px] mb-4 bg-[#2a1515] border border-[#4a1f1f]">
                    <div className="text-[13px] leading-[1.6] text-[#f87171] mb-3">{auditError}</div>
                    <button
                        onClick={onRetry}
                        disabled={isRunning}
                        aria-label="Retry audit"
                        tabIndex={0}
                        onKeyDown={(e) => e.key === "Enter" && !isRunning && onRetry()}
                        className="inline-flex items-center gap-1.5 py-2 px-4 rounded-[8px] text-[13px] font-medium border border-[#6b2525] bg-[#3a1515] text-[#fca5a5] hover:bg-[#4a1515] hover:border-[#8b2525] transition-all disabled:opacity-40 disabled:cursor-not-allowed"
                    >
                        {isRunning ? (
                            <>
                                <div className="w-3.5 h-3.5 border-2 border-[#fca5a5] border-t-transparent rounded-full animate-spin" />
                                Retrying…
                            </>
                        ) : (
                            <>↺ Retry Audit</>
                        )}
                    </button>
                </div>
            )}

            {stats && (
                <>
                    <div className="grid grid-cols-3 gap-2.5 mb-5">
                        <div className="p-4 bg-[#1e2025] border border-[#252830] rounded-[10px] text-center">
                            <div className="text-[26px] font-semibold font-sans text-[#4ade80] leading-none">{stats.pass}</div>
                            <div className="text-[12px] text-[#6b7280] mt-1.5">Passed</div>
                        </div>
                        <div className="p-4 bg-[#1e2025] border border-[#252830] rounded-[10px] text-center">
                            <div className="text-[26px] font-semibold font-sans text-[#f87171] leading-none">{stats.fail}</div>
                            <div className="text-[12px] text-[#6b7280] mt-1.5">Failed</div>
                        </div>
                        <div className="p-4 bg-[#1e2025] border border-[#252830] rounded-[10px] text-center">
                            <div className="text-[26px] font-semibold font-sans text-[#fbbf24] leading-none">{stats.warn}</div>
                            <div className="text-[12px] text-[#6b7280] mt-1.5">Warnings</div>
                        </div>
                    </div>

                    {ruleBreakdown.map((rule) => {
                        const total = rule.pass + rule.fail + rule.warn;
                        const passPct = total > 0 ? Math.round((rule.pass / total) * 100) : 0;
                        const hasFail = rule.fail > 0;
                        const hasWarn = rule.warn > 0;
                        const badgeCls = hasFail
                            ? "bg-[#2a1515] border-[#4a1f1f] text-[#f87171]"
                            : hasWarn
                            ? "bg-[#241e10] border-[#4a3810] text-[#fbbf24]"
                            : "bg-[#1a2e1e] border-[#2d5a35] text-[#4ade80]";
                        const badgeLabel = hasFail ? `${rule.fail} Failed` : hasWarn ? `${rule.warn} Warn` : "All Pass";
                        const barColor = hasFail ? "bg-[#f87171]" : hasWarn ? "bg-[#fbbf24]" : "bg-[#4ade80]";

                        return (
                            <div key={rule.key} className="mb-3.5">
                                <div className="flex justify-between items-center text-[13px] mb-1.5 text-[#d4d8dd]">
                                    <span>{rule.label}</span>
                                    <span className={`inline-flex items-center py-[2px] px-2.5 rounded-full text-[11px] font-medium whitespace-nowrap border ${badgeCls}`}>
                                        {badgeLabel}
                                    </span>
                                </div>
                                <div className="h-1 bg-[#252830] rounded-[3px] overflow-hidden">
                                    <div
                                        className={`h-full ${barColor} rounded-[3px] transition-all duration-500 ease-out`}
                                        style={{ width: `${passPct}%` }}
                                    />
                                </div>
                            </div>
                        );
                    })}

                    <div className="p-3 px-4 rounded-[10px] text-[13px] leading-[1.6] mt-4 mb-1 bg-[#0e1f12] border border-[#1e4025] text-[#4ade80]">
                        {stats.total} employees audited · {activeRulesCount} rules evaluated · {stats.pass + stats.fail + stats.warn} total checks run
                    </div>
                </>
            )}

            <div className="flex justify-between items-center mt-6">
                <button
                    onClick={onPrev}
                    disabled={isRunning}
                    className="py-2.5 px-[22px] rounded-[9px] text-[14px] font-medium cursor-pointer inline-flex items-center gap-1.5 transition-all bg-[#1e2025] text-[#9ba3af] border border-[#2e323a] hover:border-[#444850] hover:text-[#d4d8dd] disabled:opacity-40 disabled:cursor-not-allowed"
                >
                    <ArrowLeft className="w-4 h-4 mr-1" /> Back
                </button>
                <button
                    onClick={onNext}
                    disabled={isRunning || !auditReport}
                    className="py-2.5 px-[22px] rounded-[9px] text-[14px] font-medium cursor-pointer inline-flex items-center gap-1.5 transition-all bg-[#1e2025] text-[#d4d8dd] border border-[#3a3f4a] hover:border-[#5a6070] hover:bg-[#252830] disabled:opacity-35 disabled:cursor-not-allowed"
                >
                    View report <ArrowRight className="w-4 h-4 ml-1" />
                </button>
            </div>
        </>
    );
}

type ReportFilter = "ALL" | "FAIL" | "WARN" | "PASS";

function RenderReport({ auditReport, onPrev }: { auditReport: AuditReport | null; onPrev: () => void }) {
    const [activeFilter, setActiveFilter] = useState<ReportFilter>("ALL");
    const [activeRuleFilter, setActiveRuleFilter] = useState<string>("ALL");

    const stats = auditReport?.stats;
    const allResults: AuditResult[] = auditReport?.results ?? [];

    const ruleKeys = React.useMemo(() => {
        return [...new Set(allResults.map((r) => r.rule_key))];
    }, [allResults]);

    const filtered = React.useMemo(() => {
        return allResults.filter((r) => {
            const statusMatch = activeFilter === "ALL" || r.status === activeFilter;
            const ruleMatch = activeRuleFilter === "ALL" || r.rule_key === activeRuleFilter;
            return statusMatch && ruleMatch;
        });
    }, [allResults, activeFilter, activeRuleFilter]);

    const filterTabs: { label: string; value: ReportFilter }[] = [
        { label: "All", value: "ALL" },
        { label: "Failed", value: "FAIL" },
        { label: "Warnings", value: "WARN" },
        { label: "Passed", value: "PASS" },
    ];

    const statusCls = (status: string) => {
        if (status === "FAIL") return "bg-[#2a1515] border-[#4a1f1f] text-[#f87171]";
        if (status === "WARN") return "bg-[#241e10] border-[#4a3810] text-[#fbbf24]";
        return "bg-[#1a2e1e] border-[#2d5a35] text-[#4ade80]";
    };

    if (!auditReport) {
        return (
            <>
                <h2 className="text-[20px] font-semibold text-[#e2e5e9] mb-1.5 tracking-[-0.2px]">Audit Report</h2>
                <p className="text-[13px] text-[#6b7280] mb-6">No report data available. Please run the audit first.</p>
                <div className="flex justify-start mt-6">
                    <button
                        onClick={onPrev}
                        className="py-2.5 px-[22px] rounded-[9px] text-[14px] font-medium cursor-pointer inline-flex items-center gap-1.5 transition-all bg-[#1e2025] text-[#9ba3af] border border-[#2e323a] hover:border-[#444850] hover:text-[#d4d8dd]"
                    >
                        <ArrowLeft className="w-4 h-4 mr-1" /> Back
                    </button>
                </div>
            </>
        );
    }

    return (
        <>
            <h2 className="text-[20px] font-semibold text-[#e2e5e9] mb-1.5 tracking-[-0.2px]">Audit Report</h2>
            <p className="text-[13px] text-[#6b7280] mb-5 leading-[1.6]">
                {auditReport.generated_at
                    ? `Generated on ${new Date(auditReport.generated_at).toLocaleString()}`
                    : "Executive summary and per-employee results below."}
            </p>

            {/* Stats */}
            <div className="grid grid-cols-4 gap-2.5 mb-5">
                <div className="p-4 bg-[#1e2025] border border-[#252830] rounded-[10px] text-center">
                    <div className="text-[26px] font-semibold font-sans text-[#9ba3af] leading-none">{stats?.total ?? 0}</div>
                    <div className="text-[12px] text-[#6b7280] mt-1.5">Employees</div>
                </div>
                <div className="p-4 bg-[#1e2025] border border-[#252830] rounded-[10px] text-center">
                    <div className="text-[26px] font-semibold font-sans text-[#4ade80] leading-none">{stats?.pass ?? 0}</div>
                    <div className="text-[12px] text-[#6b7280] mt-1.5">Passed</div>
                </div>
                <div className="p-4 bg-[#1e2025] border border-[#252830] rounded-[10px] text-center">
                    <div className="text-[26px] font-semibold font-sans text-[#f87171] leading-none">{stats?.fail ?? 0}</div>
                    <div className="text-[12px] text-[#6b7280] mt-1.5">Failed</div>
                </div>
                <div className="p-4 bg-[#1e2025] border border-[#252830] rounded-[10px] text-center">
                    <div className="text-[26px] font-semibold font-sans text-[#fbbf24] leading-none">{stats?.warn ?? 0}</div>
                    <div className="text-[12px] text-[#6b7280] mt-1.5">Warnings</div>
                </div>
            </div>

            {/* Gemini Executive Summary */}
            {auditReport.summary && (
                <div className="bg-[#1e2025] border border-[#252830] rounded-[10px] p-4 mb-5">
                    <div className="text-[11px] font-semibold tracking-[0.07em] uppercase text-[#444850] mb-2 font-mono">
                        Executive Summary (AI-Generated)
                    </div>
                    <p className="text-[13px] leading-[1.75] text-[#9ba3af] whitespace-pre-wrap">{auditReport.summary}</p>
                </div>
            )}

            {/* Per audit-point summary */}
            <div className="mb-4">
                <div className="text-[11px] font-semibold tracking-[0.07em] uppercase text-[#444850] mb-2 font-mono">
                    Audit Point Feedback
                </div>
                {ruleKeys.map((ruleKey) => {
                    const ruleResults = allResults.filter((r) => r.rule_key === ruleKey);
                    const passC = ruleResults.filter((r) => r.status === "PASS").length;
                    const failC = ruleResults.filter((r) => r.status === "FAIL").length;
                    const warnC = ruleResults.filter((r) => r.status === "WARN").length;
                    const ruleName = ruleResults[0]?.rule_name ?? ruleKey;
                    const overallStatus = failC > 0 ? "FAIL" : warnC > 0 ? "WARN" : "PASS";

                    return (
                        <div key={ruleKey} className="mb-2 p-3 px-4 bg-[#1e2025] border border-[#252830] rounded-[10px]">
                            <div className="flex items-center justify-between mb-1">
                                <span className="text-[13px] font-medium text-[#d4d8dd]">{ruleName}</span>
                                <span className={`inline-flex items-center py-[3px] px-3 rounded-full text-[11px] font-medium whitespace-nowrap border ${statusCls(overallStatus)}`}>
                                    {overallStatus}
                                </span>
                            </div>
                            <div className="text-[12px] text-[#6b7280]">
                                {passC} passed · {failC} failed · {warnC} warnings · {ruleResults.length} total checks
                            </div>
                        </div>
                    );
                })}
            </div>

            {/* Status + Rule filters */}
            <div className="flex items-center gap-1.5 mb-3 flex-wrap">
                {filterTabs.map((tab) => (
                    <button
                        key={tab.value}
                        aria-label={`Filter by ${tab.label}`}
                        tabIndex={0}
                        onClick={() => setActiveFilter(tab.value)}
                        onKeyDown={(e) => e.key === "Enter" && setActiveFilter(tab.value)}
                        className={`py-1 px-3 rounded-full text-[12px] font-medium border transition-all ${
                            activeFilter === tab.value
                                ? "bg-[#1a2535] border-[#2a4a6b] text-[#60a5fa]"
                                : "bg-[#1e2025] border-[#252830] text-[#6b7280] hover:border-[#3a3f4a]"
                        }`}
                    >
                        {tab.label}
                    </button>
                ))}
                <div className="w-px h-4 bg-[#252830] mx-1" />
                <button
                    tabIndex={0}
                    aria-label="Show all rules"
                    onClick={() => setActiveRuleFilter("ALL")}
                    onKeyDown={(e) => e.key === "Enter" && setActiveRuleFilter("ALL")}
                    className={`py-1 px-3 rounded-full text-[12px] font-medium border transition-all ${
                        activeRuleFilter === "ALL"
                            ? "bg-[#1a2535] border-[#2a4a6b] text-[#60a5fa]"
                            : "bg-[#1e2025] border-[#252830] text-[#6b7280] hover:border-[#3a3f4a]"
                    }`}
                >
                    All Rules
                </button>
                {ruleKeys.map((key) => (
                    <button
                        key={key}
                        tabIndex={0}
                        aria-label={`Filter by rule ${key}`}
                        onClick={() => setActiveRuleFilter(key)}
                        onKeyDown={(e) => e.key === "Enter" && setActiveRuleFilter(key)}
                        className={`py-1 px-3 rounded-full text-[12px] font-medium border transition-all ${
                            activeRuleFilter === key
                                ? "bg-[#1a2535] border-[#2a4a6b] text-[#60a5fa]"
                                : "bg-[#1e2025] border-[#252830] text-[#6b7280] hover:border-[#3a3f4a]"
                        }`}
                    >
                        {RULE_LABELS[key] ?? key}
                    </button>
                ))}
            </div>

            {/* Per-employee result rows */}
            <div className="space-y-1.5 max-h-[420px] overflow-y-auto pr-1">
                {filtered.length === 0 && (
                    <div className="py-6 text-center text-[13px] text-[#6b7280]">No results match the selected filters.</div>
                )}
                {filtered.map((r, idx) => (
                    <div
                        key={idx}
                        className="flex items-start justify-between gap-2 p-3 px-[18px] bg-[#1e2025] border border-[#252830] rounded-[10px] flex-wrap sm:flex-nowrap"
                    >
                        <div className="flex-1 min-w-0">
                            <div className="flex items-baseline gap-1.5 flex-wrap">
                                <span className="text-[13.5px] font-medium text-[#d4d8dd]">{r.emp_name || "—"}</span>
                                <span className="text-[11px] text-[#6b7280] font-mono tracking-tight">{r.emp_id}</span>
                                <span className="text-[11px] text-[#444850]">·</span>
                                <span className="text-[11px] text-[#6b7280]">{RULE_LABELS[r.rule_key] ?? r.rule_name}</span>
                            </div>
                            {r.message && (
                                <div className="text-[12px] text-[#6b7280] mt-0.5 leading-[1.5]">{r.message}</div>
                            )}
                        </div>
                        <span className={`inline-flex items-center py-[5px] px-[14px] rounded-full text-[12px] font-medium whitespace-nowrap shrink-0 border ${statusCls(r.status)}`}>
                            {r.status}
                        </span>
                    </div>
                ))}
            </div>

            <div className="flex justify-between items-center mt-6">
                <button
                    onClick={onPrev}
                    className="py-2.5 px-[22px] rounded-[9px] text-[14px] font-medium cursor-pointer inline-flex items-center gap-1.5 transition-all bg-[#1e2025] text-[#9ba3af] border border-[#2e323a] hover:border-[#444850] hover:text-[#d4d8dd]"
                >
                    <ArrowLeft className="w-4 h-4 mr-1" /> Back
                </button>
                <div className="text-[12px] text-[#6b7280]">
                    Showing {filtered.length} of {allResults.length} checks
                </div>
            </div>
        </>
    );
}
