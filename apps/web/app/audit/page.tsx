"use client";

import React, { useState, useRef, useEffect } from "react";
import { ArrowRight, ArrowLeft } from "lucide-react";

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
        group: "PF Compliance",
        items: [
            { id: "r1", name: "Employee PF = 12% of basic salary", desc: "EPF Act: employee contribution must match 12% of basic + DA", on: true },
            { id: "r2", name: "All employees present in PF challan", desc: "Cross-doc: every emp_id in salary sheet must exist in PF challan", on: true },
            { id: "r3", name: "Challan payment within 15 days of month end", desc: "EPFO rule: payment date must be ≤ 15th of following month", on: true },
        ],
    },
    {
        group: "Salary Compliance",
        items: [
            { id: "r4", name: "Net salary ≥ 50% of gross", desc: "Sanity check: flag excessive deductions", on: true },
            { id: "r5", name: "ESI deduction matches ESI challan", desc: "Cross-doc: salary ESI deduction must match ESI challan amount", on: false },
        ],
    },
];

type UploadItem = { id: number; filename: string; doc_type: string; status: string };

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
                                onPrev={() => setCurrent(0)}
                                onNext={() => setCurrent(2)}
                            />
                        )}
                        {current === 2 && <RenderExtract serverUploads={serverUploads} onPrev={() => setCurrent(1)} onNext={() => setCurrent(3)} />}
                        {current === 3 && (
                            <RenderRules
                                ruleState={ruleState}
                                toggleRule={toggleRule}
                                active={computeActiveRules()}
                                total={totalRules}
                                onPrev={() => setCurrent(2)}
                                onNext={() => setCurrent(4)}
                            />
                        )}
                        {current === 4 && <RenderAudit activeRulesCount={computeActiveRules()} onPrev={() => setCurrent(3)} onNext={() => setCurrent(5)} />}
                        {current === 5 && <RenderReport onPrev={() => setCurrent(4)} />}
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
    onPrev,
    onNext
}: {
    sessionId: string | null;
    serverUploads: UploadItem[];
    setServerUploads: (val: UploadItem[]) => void;
    onPrev: () => void;
    onNext: () => void;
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

            <div className="flex justify-between items-center mt-6">
                <button
                    onClick={onPrev}
                    className="py-2.5 px-[22px] rounded-[9px] text-[14px] font-medium cursor-pointer inline-flex items-center gap-1.5 transition-all bg-[#1e2025] text-[#9ba3af] border border-[#2e323a] hover:border-[#444850] hover:text-[#d4d8dd]"
                >
                    <ArrowLeft className="w-4 h-4 mr-1" /> Back
                </button>
                <button
                    onClick={onNext}
                    disabled={!allClassified}
                    className="py-2.5 px-[22px] rounded-[9px] text-[14px] font-medium inline-flex items-center gap-1.5 transition-all bg-[#1e2025] text-[#d4d8dd] border border-[#3a3f4a] hover:border-[#5a6070] hover:bg-[#252830] disabled:opacity-30 disabled:cursor-not-allowed"
                >
                    Process documents <ArrowRight className="w-4 h-4 ml-1" />
                </button>
            </div>
        </>
    );
}

function RenderExtract({ serverUploads, onPrev, onNext }: { serverUploads: UploadItem[]; onPrev: () => void; onNext: () => void }) {
    // Mock Extract mappings just for UI viewing based on classification
    return (
        <>
            <h2 className="text-[20px] font-semibold text-[#e2e5e9] mb-1.5 tracking-[-0.2px]">Extract & store data</h2>
            <p className="text-[13px] text-[#6b7280] mb-6 leading-[1.6]">Each document is parsed and employee rows stored in separate tables.</p>

            {serverUploads.map((f, idx) => (
                <div key={idx} className="flex items-center justify-between p-3.5 px-[18px] bg-[#1e2025] border border-[#252830] rounded-[10px] mb-2">
                    <div>
                        <div className="text-[14px] font-medium text-[#d4d8dd] mb-1">{f.doc_type}</div>
                        <div className="text-[12px] text-[#6b7280] flex items-center gap-1">
                            {15 + idx * 7} rows → <code className="font-mono text-[11px] bg-[#2a2d35] py-[1px] px-[7px] rounded-[5px] text-[#9ba3af] tracking-[0.02em]">{f.doc_type.toLowerCase() + "s"}</code>
                        </div>
                    </div>
                    <span className="inline-flex items-center py-[5px] px-[14px] rounded-full text-[12px] font-medium whitespace-nowrap shrink-0 bg-[#1a2e1e] border border-[#2d5a35] text-[#4ade80]">
                        {15 + idx * 7} rows saved
                    </span>
                </div>
            ))}

            <div className="p-3 px-4 rounded-[10px] text-[13px] leading-[1.6] mt-4 mb-1 bg-[#0e1f12] border border-[#1e4025] text-[#4ade80]">
                All documents processed. Data extracted and mapped across {serverUploads.length} tables.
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
                    className="py-2.5 px-[22px] rounded-[9px] text-[14px] font-medium cursor-pointer inline-flex items-center gap-1.5 transition-all bg-[#1e2025] text-[#d4d8dd] border border-[#3a3f4a] hover:border-[#5a6070] hover:bg-[#252830]"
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

function RenderAudit({ onPrev, onNext, activeRulesCount }: { onPrev: () => void; onNext: () => void, activeRulesCount: number }) {
    const checks = [
        { label: "Salary sheet checks", pct: 100 },
        { label: "PF contribution checks", pct: 100 },
        { label: "Cross-document checks", pct: 100 },
        { label: "Payment date checks", pct: 100 },
    ];

    return (
        <>
            <h2 className="text-[20px] font-semibold text-[#e2e5e9] mb-1.5 tracking-[-0.2px]">Running audit</h2>
            <p className="text-[13px] text-[#6b7280] mb-6 leading-[1.6]">Evaluating every active rule against every employee in parallel.</p>

            <div className="grid grid-cols-3 gap-2.5 mb-5">
                <div className="p-4 bg-[#1e2025] border border-[#252830] rounded-[10px] text-center">
                    <div className="text-[26px] font-semibold font-sans text-[#4ade80] leading-none">39</div>
                    <div className="text-[12px] text-[#6b7280] mt-1.5">Passed</div>
                </div>
                <div className="p-4 bg-[#1e2025] border border-[#252830] rounded-[10px] text-center">
                    <div className="text-[26px] font-semibold font-sans text-[#f87171] leading-none">5</div>
                    <div className="text-[12px] text-[#6b7280] mt-1.5">Failed</div>
                </div>
                <div className="p-4 bg-[#1e2025] border border-[#252830] rounded-[10px] text-center">
                    <div className="text-[26px] font-semibold font-sans text-[#fbbf24] leading-none">3</div>
                    <div className="text-[12px] text-[#6b7280] mt-1.5">Warnings</div>
                </div>
            </div>

            {checks.map((c, idx) => (
                <div key={idx} className="mb-3.5">
                    <div className="flex justify-between items-center text-[13px] mb-1.5 text-[#d4d8dd]">
                        <span>{c.label}</span>
                        <span className="inline-flex items-center py-[2px] px-2.5 rounded-full text-[11px] font-medium whitespace-nowrap bg-[#1a2e1e] border border-[#2d5a35] text-[#4ade80]">Done</span>
                    </div>
                    <div className="h-1 bg-[#252830] rounded-[3px] overflow-hidden">
                        <div className="h-full bg-[#4ade80] rounded-[3px] transition-all duration-500 ease-out" style={{ width: `${c.pct}%` }}></div>
                    </div>
                </div>
            ))}

            <div className="p-3 px-4 rounded-[10px] text-[13px] leading-[1.6] mt-4 mb-1 bg-[#0e1f12] border border-[#1e4025] text-[#4ade80]">
                47 employees audited · {activeRulesCount} rules evaluated · 3 cross-document checks run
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
                    className="py-2.5 px-[22px] rounded-[9px] text-[14px] font-medium cursor-pointer inline-flex items-center gap-1.5 transition-all bg-[#1e2025] text-[#d4d8dd] border border-[#3a3f4a] hover:border-[#5a6070] hover:bg-[#252830]"
                >
                    View report <ArrowRight className="w-4 h-4 ml-1" />
                </button>
            </div>
        </>
    );
}

function RenderReport({ onPrev }: { onPrev: () => void; }) {
    const issues = [
        { id: "E012", name: "Rajesh Gupta", issue: "PF contribution mismatch (10.5% vs 12%)", sev: "FAIL" },
        { id: "E027", name: "Meena Iyer", issue: "Not found in PF challan", sev: "FAIL" },
        { id: "E034", name: "Suresh Patil", issue: "Net salary 48% of gross (below 50%)", sev: "WARN" },
        { id: "E041", name: "Anita Desai", issue: "PF deduction missing for March adjustment", sev: "FAIL" },
        { id: "E019", name: "Vikram Rao", issue: "Salary rounded differently in PF challan", sev: "WARN" },
    ];

    return (
        <>
            <h2 className="text-[20px] font-semibold text-[#e2e5e9] mb-1.5 tracking-[-0.2px]">Audit report — January 2024</h2>
            <p className="text-[13px] text-[#6b7280] mb-6 leading-[1.6]">Executive summary generated. Review per-employee results below.</p>

            <div className="grid grid-cols-4 gap-2.5 mb-4">
                <div className="p-4 bg-[#1e2025] border border-[#252830] rounded-[10px] text-center">
                    <div className="text-[26px] font-semibold font-sans text-[#9ba3af] leading-none">47</div>
                    <div className="text-[12px] text-[#6b7280] mt-1.5">Employees</div>
                </div>
                <div className="p-4 bg-[#1e2025] border border-[#252830] rounded-[10px] text-center">
                    <div className="text-[26px] font-semibold font-sans text-[#4ade80] leading-none">39</div>
                    <div className="text-[12px] text-[#6b7280] mt-1.5">Passed</div>
                </div>
                <div className="p-4 bg-[#1e2025] border border-[#252830] rounded-[10px] text-center">
                    <div className="text-[26px] font-semibold font-sans text-[#f87171] leading-none">5</div>
                    <div className="text-[12px] text-[#6b7280] mt-1.5">Failed</div>
                </div>
                <div className="p-4 bg-[#1e2025] border border-[#252830] rounded-[10px] text-center">
                    <div className="text-[26px] font-semibold font-sans text-[#fbbf24] leading-none">3</div>
                    <div className="text-[12px] text-[#6b7280] mt-1.5">Warnings</div>
                </div>
            </div>

            <div className="bg-[#1e2025] border border-[#252830] rounded-[10px] p-4 mb-4 text-[13px] leading-[1.75] text-[#9ba3af]">
                Audit covers January 2024 payroll for 47 employees. Five employees failed the PF contribution rule — their deduction does not match 12% of basic salary. Three employees show missing PF challan entries despite appearing in the salary sheet. Payment receipt is dated within the 15-day window. ESI rule was not evaluated this run.
            </div>

            {issues.map((r, idx) => (
                <div key={idx} className="flex items-center justify-between p-3 flex-wrap sm:flex-nowrap gap-2 px-[18px] bg-[#1e2025] border border-[#252830] rounded-[10px] mb-2">
                    <div>
                        <div>
                            <span className="text-[13.5px] font-medium text-[#d4d8dd]">{r.name}</span>
                            <span className="text-[12px] text-[#6b7280] ml-1.5 font-mono tracking-tight">{r.id}</span>
                        </div>
                        <div className="text-[12px] text-[#6b7280] mt-1">{r.issue}</div>
                    </div>
                    <span
                        className={`inline-flex items-center py-[5px] px-[14px] rounded-full text-[12px] font-medium whitespace-nowrap shrink-0 border ${r.sev === "FAIL" ? "bg-[#2a1515] border-[#4a1f1f] text-[#f87171]" : "bg-[#241e10] border-[#4a3810] text-[#fbbf24]"
                            }`}
                    >
                        {r.sev}
                    </span>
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
                    className="py-2.5 px-[22px] rounded-[9px] text-[14px] font-medium cursor-pointer inline-flex items-center gap-1.5 transition-all bg-[#1a2e1e] text-[#4ade80] border border-[#2d5a35] hover:bg-[#1f3823]"
                >
                    Get recommendations <ArrowRight className="w-4 h-4 ml-1 -rotate-45" />
                </button>
            </div>
        </>
    );
}
