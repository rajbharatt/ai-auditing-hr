"use client";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { AuditReport, AuditResult } from "@/lib/types";

const STATUS_STYLE: Record<string, { bg: string; text: string; border: string }> = {
    PASS: { bg: "#f0fdf4", text: "#16a34a", border: "#bbf7d0" },
    FAIL: { bg: "#fef2f2", text: "#dc2626", border: "#fecaca" },
    WARN: { bg: "#fffbeb", text: "#d97706", border: "#fde68a" },
};

export default function ReportPage({ params }: { params: { sessionId: string } }) {
    const [report, setReport] = useState<AuditReport | null>(null);
    const [loading, setLoading] = useState(true);
    const [filter, setFilter] = useState<"ALL" | "FAIL" | "WARN" | "PASS">("ALL");

    useEffect(() => {
        api.getReport(params.sessionId)
            .then(setReport)
            .catch(() => setReport(null))
            .finally(() => setLoading(false));
    }, [params.sessionId]);

    if (loading) return (
        <div style={{ padding: 60, textAlign: "center", color: "#64748b", fontFamily: "system-ui" }}>
            Loading report...
        </div>
    );

    if (!report) return (
        <div style={{ padding: 60, textAlign: "center", color: "#ef4444", fontFamily: "system-ui" }}>
            Report not found or still processing.
            <br /><a href="/upload" style={{ color: "#6366f1" }}>Start a new audit</a>
        </div>
    );

    const { stats, summary, results } = report;

    const filteredResults = filter === "ALL"
        ? results
        : results.filter((r: AuditResult) => r.status === filter);

    return (
        <main style={{ maxWidth: 960, margin: "40px auto", padding: "0 24px", fontFamily: "system-ui, sans-serif" }}>

            {/* Header */}
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 28 }}>
                <div>
                    <h1 style={{ fontSize: 24, fontWeight: 600, margin: 0 }}>Audit Report</h1>
                    <p style={{ color: "#64748b", margin: "4px 0 0", fontSize: 14 }}>
                        Generated {new Date(report.generated_at).toLocaleString()}
                    </p>
                </div>
                <a href="/upload" style={{
                    padding: "8px 20px", borderRadius: 8, background: "#f1f5f9",
                    color: "#475569", textDecoration: "none", fontSize: 14,
                }}>New audit</a>
            </div>

            {/* Stats row */}
            <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 16, marginBottom: 32 }}>
                {[
                    { label: "Employees", value: stats.total, color: "#6366f1" },
                    { label: "Passed", value: stats.pass, color: "#16a34a" },
                    { label: "Failed", value: stats.fail, color: "#dc2626" },
                    { label: "Warnings", value: stats.warn, color: "#d97706" },
                ].map(s => (
                    <div key={s.label} style={{
                        padding: "20px 16px", borderRadius: 12, background: "#f8fafc",
                        textAlign: "center", border: "1px solid #f1f5f9",
                    }}>
                        <p style={{ margin: 0, fontSize: 32, fontWeight: 700, color: s.color }}>{s.value}</p>
                        <p style={{ margin: "4px 0 0", fontSize: 13, color: "#64748b" }}>{s.label}</p>
                    </div>
                ))}
            </div>

            {/* Summary */}
            <div style={{ padding: "24px", background: "#f8fafc", borderRadius: 12, marginBottom: 32, border: "1px solid #f1f5f9" }}>
                <h2 style={{ fontSize: 16, fontWeight: 600, marginTop: 0, marginBottom: 12 }}>Executive Summary</h2>
                <p style={{ margin: 0, lineHeight: 1.8, color: "#374151", fontSize: 15 }}>{summary}</p>
            </div>

            {/* Filter tabs */}
            <div style={{ display: "flex", gap: 8, marginBottom: 16 }}>
                {(["ALL", "FAIL", "WARN", "PASS"] as const).map(f => (
                    <button key={f} onClick={() => setFilter(f)} style={{
                        padding: "6px 18px", borderRadius: 20, border: "1px solid",
                        cursor: "pointer", fontSize: 13, fontWeight: filter === f ? 500 : 400,
                        background: filter === f ? (STATUS_STYLE[f]?.bg ?? "#f1f5f9") : "transparent",
                        color: filter === f ? (STATUS_STYLE[f]?.text ?? "#475569") : "#64748b",
                        borderColor: filter === f ? (STATUS_STYLE[f]?.border ?? "#e2e8f0") : "#e2e8f0",
                    }}>
                        {f} {f !== "ALL" && `(${results.filter((r: AuditResult) => r.status === f).length})`}
                    </button>
                ))}
            </div>

            {/* Results table */}
            <div style={{ borderRadius: 12, overflow: "hidden", border: "1px solid #f1f5f9" }}>
                <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 14 }}>
                    <thead>
                        <tr style={{ background: "#f8fafc" }}>
                            {["Employee", "Rule", "Status", "Finding"].map(h => (
                                <th key={h} style={{
                                    padding: "12px 16px", textAlign: "left", fontWeight: 500,
                                    color: "#475569", borderBottom: "1px solid #f1f5f9",
                                }}>{h}</th>
                            ))}
                        </tr>
                    </thead>
                    <tbody>
                        {filteredResults.map((r, i) => (
                            <tr key={i} style={{ borderBottom: "1px solid #f1f5f9" }}>
                                <td style={{ padding: "16px" }}>
                                    <div style={{ fontWeight: 500, color: "#1e293b" }}>{r.emp_name}</div>
                                    <div style={{ fontSize: 12, color: "#94a3b8" }}>{r.emp_id}</div>
                                </td>
                                <td style={{ padding: "16px", color: "#475569" }}>{r.rule_name}</td>
                                <td style={{ padding: "16px" }}>
                                    <span style={{
                                        padding: "4px 10px", borderRadius: 6, fontSize: 12, fontWeight: 500,
                                        background: STATUS_STYLE[r.status].bg,
                                        color: STATUS_STYLE[r.status].text,
                                        border: `1px solid ${STATUS_STYLE[r.status].border}`,
                                    }}>{r.status}</span>
                                </td>
                                <td style={{ padding: "16px", color: "#64748b", maxWidth: 300 }}>{r.message}</td>
                            </tr>
                        ))}
                    </tbody>
                </table>
            </div>
        </main>
    );
}
