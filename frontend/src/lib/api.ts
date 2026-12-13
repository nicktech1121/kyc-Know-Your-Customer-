import {
  DocumentType,
  KycDocument,
  KycStatus,
  KycSubmission,
  User,
} from "@/types/kyc";

const RAW_API_URL =
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

const API_BASE = RAW_API_URL.endsWith("/api/v1")
  ? RAW_API_URL
  : `${RAW_API_URL.replace(/\/+$/, "")}/api/v1`;

export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem("kyc_token");
}

export function setToken(token: string): void {
  localStorage.setItem("kyc_token", token);
}

export function clearToken(): void {
  localStorage.removeItem("kyc_token");
}

async function apiFetch<T>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const token = getToken();
  const headers = new Headers(options.headers || {});

  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (!(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });

  if (!res.ok) {
    let message = `Erreur HTTP ${res.status}`;
    try {
      const err = await res.json();
      if (err?.detail) {
        message =
          typeof err.detail === "string"
            ? err.detail
            : JSON.stringify(err.detail);
      }
    } catch {
      // ignorer si réponse non-JSON
    }
    throw new Error(message);
  }

  if (res.status === 204) {
    return undefined as T;
  }
  return res.json() as Promise<T>;
}

// --- Auth ---
export async function registerUser(
  email: string,
  password: string,
  full_name?: string
): Promise<User> {
  return apiFetch<User>("/auth/register", {
    method: "POST",
    body: JSON.stringify({ email, password, full_name: full_name || null }),
  });
}

export async function loginUser(
  email: string,
  password: string
): Promise<{ access_token: string; token_type: string }> {
  return apiFetch("/auth/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
}

export async function getCurrentUser(): Promise<User> {
  return apiFetch<User>("/auth/me");
}

// --- KYC Utilisateur ---
export async function createOrGetSubmission(): Promise<KycSubmission> {
  return apiFetch<KycSubmission>("/kyc/submissions", { method: "POST" });
}

export async function listMySubmissions(): Promise<KycSubmission[]> {
  return apiFetch<KycSubmission[]>("/kyc/submissions");
}

export async function getSubmission(id: string): Promise<KycSubmission> {
  return apiFetch<KycSubmission>(`/kyc/submissions/${id}`);
}

export async function uploadKycDocument(
  submissionId: string,
  docType: DocumentType,
  file: File,
  appendSequence = false
): Promise<KycDocument> {
  const formData = new FormData();
  formData.append("doc_type", docType);
  formData.append("file", file);
  formData.append("append_sequence", String(appendSequence));

  return apiFetch<KycDocument>(`/kyc/submissions/${submissionId}/documents`, {
    method: "POST",
    body: formData,
  });
}

export async function uploadSelfieSequence(
  submissionId: string,
  files: File[]
): Promise<KycDocument[]> {
  const uploaded: KycDocument[] = [];
  for (let i = 0; i < files.length; i++) {
    // Frame 0 : remplace une éventuelle ancienne séquence ; frames > 0 : s'ajoutent à la séquence
    const doc = await uploadKycDocument(submissionId, "selfie", files[i], i > 0);
    uploaded.push(doc);
  }
  return uploaded;
}

export async function submitKycForProcessing(
  submissionId: string
): Promise<KycSubmission> {
  return apiFetch<KycSubmission>(`/kyc/submissions/${submissionId}/submit`, {
    method: "POST",
  });
}

// --- KYC Admin ---
export async function adminListSubmissions(
  status?: KycStatus | ""
): Promise<KycSubmission[]> {
  const query = status ? `?status=${encodeURIComponent(status)}` : "";
  return apiFetch<KycSubmission[]>(`/admin/kyc/submissions${query}`);
}

export async function adminDecideSubmission(
  submissionId: string,
  decision: "approved" | "rejected",
  review_notes: string,
  purge_documents: boolean
): Promise<KycSubmission> {
  return apiFetch<KycSubmission>(
    `/admin/kyc/submissions/${submissionId}/decision`,
    {
      method: "POST",
      body: JSON.stringify({ decision, review_notes, purge_documents }),
    }
  );
}

export async function adminFetchDocumentBlobUrl(
  documentId: string
): Promise<string> {
  const token = getToken();
  const res = await fetch(`${API_BASE}/admin/kyc/documents/${documentId}/content`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) {
    throw new Error("Impossible de charger l'aperçu du document");
  }
  const blob = await res.blob();
  return URL.createObjectURL(blob);
}
