import type {
    UploadSession,
    PipelineStatus,
    AuditReport,
    AuditRule,
    ProcessSessionResponse,
    ExtractedDocumentData,
} from "./types";

const BASE = process.env.NEXT_PUBLIC_API_URL as string;

async function fetchJSON<T>(url: string, options?: RequestInit): Promise<T> {
    const res = await fetch(url, options);
    if (!res.ok) {
        const text = await res.text();
        throw new Error(`${res.status}: ${text}`);
    }
    return res.json();
}

export const api = {
    async uploadDocuments(files: File[], companyId: number): Promise<UploadSession> {
        const form = new FormData();
        files.forEach(f => form.append("files", f));
        return fetchJSON<UploadSession>(
            `${BASE}/api/upload?company_id=${companyId}`,
            { method: "POST", body: form },
        );
    },

    async getStatus(sessionId: string): Promise<PipelineStatus> {
        return fetchJSON<PipelineStatus>(`${BASE}/api/upload/${sessionId}/status`);
    },

    async processDocuments(sessionId: string): Promise<ProcessSessionResponse> {
        return fetchJSON<ProcessSessionResponse>(`${BASE}/api/upload/${sessionId}/process`, {
            method: "POST",
        });
    },

    async getExtractedDocumentData(sessionId: string, uploadId: number): Promise<ExtractedDocumentData> {
        return fetchJSON<ExtractedDocumentData>(`${BASE}/api/upload/${sessionId}/documents/${uploadId}/extracted`);
    },

    async getReport(sessionId: string): Promise<AuditReport> {
        return fetchJSON<AuditReport>(`${BASE}/api/report/${sessionId}`);
    },

    async runAudit(sessionId: string): Promise<AuditReport> {
        return fetchJSON<AuditReport>(`${BASE}/api/audit/${sessionId}/run`, {
            method: "POST",
        });
    },

    async getRules(companyId: number): Promise<AuditRule[]> {
        return fetchJSON<AuditRule[]>(`${BASE}/api/rules/${companyId}`);
    },

    async updateRule(ruleId: number, data: Partial<AuditRule>): Promise<AuditRule> {
        return fetchJSON<AuditRule>(`${BASE}/api/rules/${ruleId}`, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(data),
        });
    },
};
