export type ClassifiedDocument = {
  id: number;
  filename: string;
  doc_type: string;
  status: string;
};

export type UploadSession = {
  session_id: string;
  status: string;
  uploads: ClassifiedDocument[];
};

export type PipelineStatus = {
  status: "processing" | "complete" | "failed";
  current_node: string;
  report_id?: number;
  errors?: string[];
};

export type AuditResult = {
  emp_id: string;
  emp_name: string;
  rule_key: string;
  rule_name: string;
  status: "PASS" | "FAIL" | "WARN";
  message: string;
};

export type ReportStats = {
  total: number;
  pass: number;
  fail: number;
  warn: number;
};

export type AuditReport = {
  session_id: string;
  stats: ReportStats;
  summary: string;
  results: AuditResult[];
  generated_at: string;
};

export type AuditRule = {
  id: number;
  rule_key: string;
  rule_name: string;
  description: string;
  rule_config: Record<string, unknown>;
  is_active: boolean;
};
